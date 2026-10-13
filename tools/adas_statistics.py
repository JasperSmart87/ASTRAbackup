"""Scoped, corrected bootstrap primitive reused from ADAS's DROP metric utility.

Copyright 2025 Shengran Hu. Licensed under Apache-2.0; the unchanged license is
THIRD_PARTY/ADAS-LICENSE. Original: C:/Nova/ADAS-main/_drop/utils.py,
bootstrap_confidence_interval (lines251-298 in this checkout).

The resample -> sample mean -> central percentile algorithm below is copied
from that actual source. Nova corrections multiply percentile fractions by100,
use an isolated deterministic RNG, validate inputs and return numeric intervals.
The caller resamples independent activities' PAIRED gains, not revisions as if
they were independent examples. No search/agent source execution occurs here.
NumPy is lazy and is needed only for offline scoring, never data preparation.
"""
from __future__ import annotations

import math
from typing import Sequence


def bootstrap_confidence_interval(data: Sequence[float], num_bootstrap_samples: int = 2000,
                                  confidence_level: float = .95, *, seed: int = 0) -> dict:
    """Return numeric bounds in the same units as the input data.

    This is the corrected ADAS mean-bootstrap algorithm, not an assertion of
    causal improvement. Small data and evaluation-driven selection remain limits.
    """
    if len(data) < 2:
        raise ValueError("bootstrap needs at least two independent activities")
    if (type(num_bootstrap_samples) is not int or not 500 <= num_bootstrap_samples <= 100000 or
            not isinstance(confidence_level, (float, int)) or isinstance(confidence_level, bool) or
            not math.isfinite(confidence_level) or not 0 < confidence_level < 1 or
            type(seed) is not int or seed < 0):
        raise ValueError("invalid bootstrap bounds, confidence or seed")
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in data):
        raise ValueError("bootstrap observations must be finite numbers")
    import numpy as np

    # Source-faithful ADAS core: resample observations, retain each sample mean.
    data = np.array(data)
    bootstrap_means = []
    rng = np.random.default_rng(seed)
    for _ in range(num_bootstrap_samples):
        bootstrap_sample = rng.choice(data, size=len(data), replace=True)
        bootstrap_mean = np.mean(bootstrap_sample)
        bootstrap_means.append(bootstrap_mean)
    bootstrap_means = np.array(bootstrap_means)
    lower_percentile = (1.0 - confidence_level) / 2.0
    upper_percentile = 1.0 - lower_percentile
    ci_lower = np.percentile(bootstrap_means, lower_percentile * 100)
    ci_upper = np.percentile(bootstrap_means, upper_percentile * 100)
    median = np.median(bootstrap_means)
    return {"lower": float(ci_lower), "upper": float(ci_upper), "median": float(median),
            "mean": float(np.mean(data)), "confidence_level": float(confidence_level),
            "bootstrap_samples": num_bootstrap_samples, "subjects": len(data), "seed": seed,
            "method": "ADAS DROP mean bootstrap; corrected percentile units and deterministic RNG"}
