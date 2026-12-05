"""Scale-specific Betti counts and explicit persistence/component summaries."""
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


def compute_betti(point_cloud, max_dim: int = 1, threshold: float = -1.0,
                  *, filtration_scale: float | None = None) -> Dict[str, Any]:
    """Persistence features, with Betti counts only at an explicit scale.

    Ripser's filtration parameter is a maximum edge distance in the point
    cloud metric, not a ball radius. At a chosen scale, a class is present
    exactly when birth <= scale < death. A nonnegative legacy threshold
    supplies that scale when filtration_scale is omitted; -1 keeps the full
    filtration without inventing an observation scale. Unspecified counts
    and dimensions not computed are None, rather than an unmeasured zero.
    Oversized clouds are deterministically subsampled and disclosed.
    """
    unknown = {"betti0": None, "betti1": None}
    try:
        arr = np.asarray(point_cloud, dtype=float)
        dimension = int(max_dim)
        cutoff = float(threshold)
        scale = (float(filtration_scale) if filtration_scale is not None
                 else cutoff if cutoff >= 0 else None)
        if arr.ndim != 2 or not arr.shape[0] or not arr.shape[1]:
            raise ValueError(f"Expected nonempty 2D point array, got shape {arr.shape}")
        if not np.all(np.isfinite(arr)):
            raise ValueError("Point coordinates must be finite")
        if dimension < 0 or not np.isfinite(cutoff):
            raise ValueError("max_dim must be nonnegative and threshold finite")
        if scale is not None and (not np.isfinite(scale) or scale < 0):
            raise ValueError("filtration_scale must be finite and nonnegative")
        if scale is not None and cutoff >= 0 and scale > cutoff:
            raise ValueError("filtration_scale exceeds the computed threshold")
    except (TypeError, ValueError, OverflowError) as exc:
        return {**unknown, "error": str(exc), "method": "error"}

    n_in = int(arr.shape[0])
    provenance = {"filtration_scale": scale,
                  "scale_semantics": "maximum metric edge distance; birth <= scale < death"}
    if n_in > MAX_BETTI_POINTS:
        idx = np.random.default_rng(0).choice(n_in, size=MAX_BETTI_POINTS, replace=False)
        arr = arr[idx]
        provenance.update(subsampled_from=n_in, subsampled_to=MAX_BETTI_POINTS)

    backend_error = None
    if _RIPSER_OK:
        try:
            kwargs = {"maxdim": dimension}
            if cutoff >= 0:
                kwargs["thresh"] = cutoff
            diagrams = _ripser_mod.ripser(arr, **kwargs)["dgms"]
            counts = {str(i): int(len(dgm)) for i, dgm in enumerate(diagrams)}
            finite_counts = {str(i): int(np.sum(np.isfinite(dgm[:, 1])))
                             for i, dgm in enumerate(diagrams)}
            out = {**unknown, **provenance, "method": "ripser", "diagrams": diagrams,
                   "persistence_feature_counts": counts,
                   "finite_death_feature_counts": finite_counts}
            if scale is not None:
                for i in (0, 1):
                    if i < len(diagrams):
                        dgm = diagrams[i]
                        out[f"betti{i}"] = int(np.sum((dgm[:, 0] <= scale)
                                                     & (scale < dgm[:, 1])))
            else:
                out["note"] = "Specify filtration_scale to measure Betti counts at a chosen scale."
            return out
        except Exception as exc:  # noqa: BLE001
            backend_error = f"{type(exc).__name__}: {exc}"

    # The proxy estimates dominant components across radii. It cannot certify
    # Betti counts at the caller's filtration scale or an unmeasured H1 zero.
    try:
        from astra_tools.topology import dominant_b0
        b0 = int(dominant_b0(arr))
        return {**unknown, **provenance, "method": "proxy",
                "dominant_components_proxy": b0,
                "backend_error": backend_error,
                "note": "Dominant-component proxy only; scale-specific Betti counts require ripser."}
    except Exception as exc:  # noqa: BLE001
        return {**unknown, **provenance, "method": "error",
                "error": f"No persistence backend or component proxy: {type(exc).__name__}: {exc}",
                "backend_error": backend_error}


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
