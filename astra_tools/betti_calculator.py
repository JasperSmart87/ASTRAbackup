"""Betti numbers via ripser when available; topology.dominant_b0 fallback."""
from __future__ import annotations

from typing import Any, Dict

import numpy as np

_RIPSER_OK = False
try:
    import ripser as _ripser_mod  # type: ignore
    _RIPSER_OK = True
except ImportError:
    pass


MAX_BETTI_POINTS = int(__import__("os").environ.get("ASTRA_BETTI_MAX_POINTS", "2500"))


def compute_betti(point_cloud, max_dim: int = 1, threshold: float = -1.0) -> Dict[str, Any]:
    """
    Compute Betti numbers from a point cloud.

    Returns dict with betti0, betti1, method ('ripser'|'proxy'), optional error.
    Point clouds larger than MAX_BETTI_POINTS are randomly subsampled (seeded)
    so a call cannot burn a full cycle on a guaranteed timeout (Ticket 13).
    """
    arr = np.asarray(point_cloud, dtype=float)
    if arr.ndim != 2:
        return {"error": f"Expected 2D array, got shape {arr.shape}", "method": "error",
                "betti0": 0, "betti1": 0}

    _subsampled = False
    _n_in = int(arr.shape[0])
    if _n_in > MAX_BETTI_POINTS:
        rng = np.random.default_rng(0)
        idx = rng.choice(_n_in, size=MAX_BETTI_POINTS, replace=False)
        arr = arr[idx]
        _subsampled = True

    if _RIPSER_OK:
        try:
            kwargs = {"maxdim": int(max_dim)}
            if threshold > 0:
                kwargs["thresh"] = threshold
            result = _ripser_mod.ripser(arr, **kwargs)
            diagrams = result["dgms"]

            def _count_finite(dgm):
                return int(np.sum(np.isfinite(dgm[:, 1]))) if len(dgm) > 0 else 0

            betti0 = len(diagrams[0]) if len(diagrams) > 0 else 0
            betti1 = _count_finite(diagrams[1]) if len(diagrams) > 1 else 0
            out = {"betti0": betti0, "betti1": betti1, "method": "ripser", "diagrams": diagrams}
            if _subsampled:
                out["subsampled_from"] = _n_in
                out["subsampled_to"] = MAX_BETTI_POINTS
                out["note"] = (
                    f"point cloud subsampled {_n_in}->{MAX_BETTI_POINTS} "
                    f"(ripser timeout guard; ASTRA_BETTI_MAX_POINTS to change)"
                )
            return out
        except Exception as e:  # noqa: BLE001
            pass  # fall through to proxy

    # Proxy: Betti-0 only via topology.dominant_b0
    try:
        from astra_tools.topology import dominant_b0
    except Exception:
        try:
            from topology import dominant_b0  # sibling import
        except Exception as e:  # noqa: BLE001
            return {
                "error": (
                    "ripser not installed and topology.dominant_b0 unavailable. "
                    "INSTALL: ripser  OR  use astra_tools.topology.dominant_b0"
                ),
                "method": "error",
                "betti0": 0,
                "betti1": 0,
            }
    b0 = int(dominant_b0(arr))
    return {
        "betti0": b0,
        "betti1": 0,
        "method": "proxy",
        "note": "Betti-1 requires ripser (pip install ripser). Betti-0 via dominant_b0.",
    }


# legacy alias
def calculate_betti(point_cloud, **kwargs):
    r = compute_betti(point_cloud, **kwargs)
    return {"beta_0": r.get("betti0", 0), "beta_1": r.get("betti1", 0), **r}


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    circle = np.column_stack([
        np.cos(np.linspace(0, 2 * np.pi, 60, endpoint=False)),
        np.sin(np.linspace(0, 2 * np.pi, 60, endpoint=False)),
    ])
    print(compute_betti(circle))
