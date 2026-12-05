"""Constructed diagrams and fresh numeric clouds; no model or live state."""
from types import SimpleNamespace
import numpy as np
import pytest
from astra_tools import betti_calculator as bc, fractals

@pytest.fixture
def diagrams(monkeypatch):
    calls=[]
    dgms=[np.array([[0,.5],[0,1],[0,np.inf]]),
          np.array([[.5,1],[1,2],[1,np.inf]])]
    def ripser(arr,**kwargs):
        calls.append((arr.copy(),kwargs))
        return {"dgms":dgms[:kwargs["maxdim"]+1]}
    monkeypatch.setattr(bc,"_RIPSER_OK",True)
    monkeypatch.setattr(bc,"_ripser_mod",SimpleNamespace(ripser=ripser),raising=False)
    return calls

def test_no_scale_does_not_certify_persistence_totals_as_betti(diagrams):
    r=bc.compute_betti([[0,0],[1,0],[0,1]])
    assert r["betti0"] is None and r["betti1"] is None
    assert r["persistence_feature_counts"] == {"0":3,"1":3}
    assert r["finite_death_feature_counts"] == {"0":2,"1":2}
    assert "thresh" not in diagrams[0][1]

@pytest.mark.parametrize("scale,b0,b1",[(0,3,0),(.5,2,1),(1,1,2),(2,1,1)])
def test_birth_inclusive_death_exclusive_counts(diagrams,scale,b0,b1):
    r=bc.compute_betti([[0,0],[1,0]],filtration_scale=scale)
    assert (r["betti0"],r["betti1"]) == (b0,b1)
    assert r["filtration_scale"] == scale
    assert "edge distance" in r["scale_semantics"]

def test_legacy_threshold_supplies_observation_scale(diagrams):
    r=bc.compute_betti([[0,0],[1,0]],threshold=1)
    assert (r["betti0"],r["betti1"]) == (1,2)
    assert diagrams[0][1]["thresh"] == 1

def test_uncomputed_dimension_is_unknown(diagrams):
    r=bc.calculate_betti([[0,0],[1,0]],max_dim=0,filtration_scale=.5)
    assert r["beta_0"] == 2 and r["beta_1"] is None

@pytest.mark.parametrize("kwargs",[{"filtration_scale":np.nan},{"filtration_scale":np.inf},
    {"filtration_scale":-1},{"threshold":1,"filtration_scale":2},{"threshold":np.inf}])
def test_invalid_or_uncomputed_scale_refuses_before_backend(diagrams,kwargs):
    r=bc.compute_betti([[0,0],[1,0]],**kwargs)
    assert r["method"] == "error" and r["betti0"] is None
    assert diagrams == []

def test_nonfinite_coordinates_refuse_before_backend(diagrams):
    assert bc.compute_betti([[np.nan,0]])["method"] == "error"
    assert diagrams == []

def test_subsampling_disclosed_and_deterministic(diagrams,monkeypatch):
    monkeypatch.setattr(bc,"MAX_BETTI_POINTS",3)
    cloud=np.arange(20).reshape(10,2)
    a=bc.compute_betti(cloud); b=bc.compute_betti(cloud)
    assert (a["subsampled_from"],a["subsampled_to"]) == (10,3)
    np.testing.assert_array_equal(diagrams[0][0],diagrams[1][0])

def test_proxy_does_not_invent_h1_zero_or_scale_specific_h0(monkeypatch):
    from astra_tools import topology
    monkeypatch.setattr(bc,"_RIPSER_OK",False)
    monkeypatch.setattr(topology,"dominant_b0",lambda arr:2)
    r=bc.compute_betti([[0,0],[1,0]],filtration_scale=.5)
    assert r["method"] == "proxy" and r["dominant_components_proxy"] == 2
    assert r["betti0"] is None and r["betti1"] is None

def test_mandelbrot_retains_interior_and_reports_finite_iteration_geometry():
    points=fractals.mandelbrot_interior(1000,seed=4,max_iter=40)
    assert points.shape == (1000,2) and np.all(np.isfinite(points))
    # A disk well inside the main cardioid must occur in this area sample;
    # this cannot truthfully be described as sampling only its boundary.
    assert np.any(np.linalg.norm(points,axis=1)<.1)
    np.testing.assert_array_equal(points,fractals.mandelbrot(1000,seed=4,max_iter=40))
