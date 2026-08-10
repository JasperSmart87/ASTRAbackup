# -*- coding: utf-8 -*-
"""box_count under-sample guard + koch densify (live log order=4 n=257)."""
from astra_tools.fractals import box_count_dimension, koch_curve, sierpinski
import pytest


def test_sierpinski_small_raises():
    with pytest.raises(ValueError, match="under-sampled"):
        box_count_dimension(sierpinski(100))


def test_sierpinski_large_ok():
    d = box_count_dimension(sierpinski(40000))
    assert 1.4 < d < 1.7


def test_koch_order4_dense_enough_for_box_count():
    """Live: koch_curve(4) was 257 pts and raised; densify to n>=1024."""
    pts = koch_curve(4)
    assert pts.shape[0] >= 1024, pts.shape
    d = box_count_dimension(pts)
    assert d == d  # not nan
    assert 0.5 < float(d) < 2.5
