"""Betti-0 style cluster count (numpy-only single-linkage gap heuristic)."""
from __future__ import annotations

import numpy as np


def _pairwise_min_dist(points: np.ndarray) -> np.ndarray:
    """Return condensed upper-triangle distances for hierarchical gap."""
    n = len(points)
    # for modest n use full matrix
    d = np.sqrt(((points[:, None, :] - points[None, :, :]) ** 2).sum(axis=2))
    return d


def dominant_b0(points: np.ndarray, gap_factor: float = 3.0, max_points: int = 400) -> int:
    """
    Estimate significant connected-component count (Betti-0 proxy).

    Uses single-linkage style: agglomerate by nearest-neighbor distances and
    cut at the largest gap * gap_factor above the median merge distance.
    """
    pts = np.asarray(points, dtype=float)
    if pts.ndim != 2 or len(pts) < 2:
        return int(max(len(pts), 0))
    if len(pts) > max_points:
        rng = np.random.default_rng(0)
        idx = rng.choice(len(pts), size=max_points, replace=False)
        pts = pts[idx]
    n = len(pts)
    # Union-find on sorted edges
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> bool:
        ra, rb = find(a), find(b)
        if ra == rb:
            return False
        parent[rb] = ra
        return True

    dmat = _pairwise_min_dist(pts)
    edges = []
    for i in range(n):
        for j in range(i + 1, n):
            edges.append((dmat[i, j], i, j))
    edges.sort(key=lambda t: t[0])
    merges = []
    for dist, i, j in edges:
        if union(i, j):
            merges.append(dist)
            if len(merges) >= n - 1:
                break
    if len(merges) < 2:
        return 1
    merges = np.asarray(merges, dtype=float)
    # gaps between successive merges
    gaps = np.diff(merges)
    if len(gaps) == 0:
        return 1
    med = float(np.median(merges)) + 1e-12
    # count merges that jump more than gap_factor * median scale after early merges
    thr = gap_factor * med
    # number of clusters ≈ 1 + number of large late gaps
    large = int(np.sum(gaps > thr))
    return max(1, large + 1)


def b0_curve(points: np.ndarray, radii: int = 12, max_points: int = 350) -> list:
    """Components vs radius curve (coarse).

    HOTFIX 2026-08-03: subsample large clouds. Full 9000x9000 pairwise
    hung EXPERIMENT past 60s (log: family_switch_b0_s44 timeout).
    """
    pts = np.asarray(points, dtype=float)
    if len(pts) < 2:
        return [(0.0, len(pts))]
    if len(pts) > max_points:
        rng = np.random.default_rng(0)
        idx = rng.choice(len(pts), size=max_points, replace=False)
        pts = pts[idx]
    dmat = _pairwise_min_dist(pts)
    flat = dmat[np.triu_indices(len(pts), 1)]
    rs = np.linspace(float(flat.min()), float(np.percentile(flat, 90)), radii)
    out = []
    for r in rs:
        # count connected components at threshold r
        n = len(pts)
        parent = list(range(n))

        def find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for i in range(n):
            for j in range(i + 1, n):
                if dmat[i, j] <= r:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[rj] = ri
        comps = len({find(i) for i in range(n)})
        out.append((float(r), int(comps)))
    return out


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    a = rng.normal(size=(80, 2))
    b = rng.normal(size=(80, 2)) + np.array([6.0, 0.0])
    pts = np.vstack([a, b])
    print(f"clusters={dominant_b0(pts)}")
