"""ASTRA_BOXCOUNT_OCCUPANCY: box_count_dimension judges under-sampling from the boxes the points fill.

Her real C29 calls (26 Oct 2026): sierpinski(n_points=2048) then box_count_dimension with the
default, k_max=8, k_min=3..7, k_max=9/10/11/15. Switch 0 must give exactly the old numbers and
errors; switch 1 must measure near log3/log2 and give the true reason when a scale is too fine.
"""
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from astra_tools import fractals as fx  # noqa: E402

GASKET = math.log(3) / math.log(2)


@pytest.fixture
def pts2048():
    return fx.sierpinski(n_points=2048)


def _set(monkeypatch, v):
    if v is None:
        monkeypatch.delenv("ASTRA_BOXCOUNT_OCCUPANCY", raising=False)
    else:
        monkeypatch.setenv("ASTRA_BOXCOUNT_OCCUPANCY", v)


@pytest.mark.parametrize("v", [None, "0", "", "true", "yes", "2"])
def test_off_is_exactly_as_before(monkeypatch, pts2048, v):
    _set(monkeypatch, v)
    assert fx.box_count_dimension(pts2048) == pytest.approx(1.4098464005087548, abs=1e-12)
    assert fx.box_count_dimension(pts2048, k_max=8) == pytest.approx(1.245521, abs=1e-6)
    assert fx.box_count_dimension(pts2048, k_min=3, k_max=7) == pytest.approx(1.344416, abs=1e-6)
    with pytest.raises(ValueError, match=r"n=2048 needs n>=16384 for k_max=11.*k_max=8 is the most"):
        fx.box_count_dimension(pts2048, k_max=11)
    with pytest.raises(TypeError):
        fx.box_count_dimension(pts2048, k_max=None)
    assert repr(fx.box_count_dimension.__defaults__[1]) == "7"


def test_on_her_default_call_measures_the_gasket(monkeypatch, pts2048):
    _set(monkeypatch, "1")
    d = fx.box_count_dimension(pts2048)
    assert abs(d - GASKET) < 0.05
    assert abs(d - 1.59) < 0.05
    assert fx.box_count_dimension(pts2048, k_max=None) == d


@pytest.mark.parametrize("kw", [dict(k_max=11), dict(k_min=2, k_max=9), dict(k_min=1, k_max=15),
                                dict(k_max=10), dict(k_max=8), dict(k_min=3, k_max=7), dict(k_min=5, k_max=7)])
def test_on_too_fine_gives_true_reason_and_working_k(monkeypatch, pts2048, kw):
    _set(monkeypatch, "1")
    with pytest.raises(ValueError) as e:
        fx.box_count_dimension(pts2048, **kw)
    msg = str(e.value)
    assert "under-sampled" in msg and "points per box" in msg and "Boxes filled:" in msg
    if kw.get("k_min", 2) < 5:
        assert "k_max=5 is the finest scale" in msg
        assert abs(fx.box_count_dimension(pts2048, k_min=kw.get("k_min", 2), k_max=5) - GASKET) < 0.05


def test_on_her_explicit_valid_choice_is_honoured(monkeypatch, pts2048):
    _set(monkeypatch, "1")
    assert fx.box_count_dimension(pts2048, k_max=5) == pytest.approx(1.58123, abs=1e-4)
    assert fx.box_count_dimension(pts2048, k_max=4) == pytest.approx(1.591102, abs=1e-4)


@pytest.mark.parametrize("n", [1000, 4096, 8192, 32000, 262144])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_on_gasket_many_sizes(monkeypatch, n, seed):
    _set(monkeypatch, "1")
    assert abs(fx.box_count_dimension(fx.sierpinski(n, seed=seed)) - GASKET) < 0.05


def test_on_other_shapes(monkeypatch):
    _set(monkeypatch, "1")
    rng = np.random.default_rng(0)
    t = rng.random(4096)
    assert abs(fx.box_count_dimension(np.c_[t, 0.3 * t]) - 1.0) < 0.05
    assert abs(fx.box_count_dimension(rng.random((4096, 2))) - 2.0) < 0.05


def test_on_bad_inputs(monkeypatch):
    _set(monkeypatch, "1")
    with pytest.raises(ValueError, match="k_max > k_min"):
        fx.box_count_dimension(fx.sierpinski(2048), k_min=8, k_max=6)
    with pytest.raises(ValueError, match="too few to fit a slope"):
        fx.box_count_dimension(fx.sierpinski(20))
    with pytest.raises(ValueError, match=r"shape \(n,2\)"):
        fx.box_count_dimension(np.arange(10.0))
