"""Item-1: reliable tool growth — koch_curve seed + FORGE placeholder rescue."""
from __future__ import annotations

import ast
import os
from unittest.mock import MagicMock

from astra_tools.fractals import box_count_dimension, koch_curve, sierpinski
from dream_exec import ChainExecutorMixin


def test_koch_curve_exists_and_runs():
    pts = koch_curve(5)
    assert pts.ndim == 2 and pts.shape[1] == 2
    assert len(pts) > 100
    d = box_count_dimension(pts)
    assert d == d  # not NaN
    assert 0.8 < d < 1.8  # near theoretical ~1.26


def test_koch_vs_sierp_experiment_shape():
    dk = box_count_dimension(koch_curve(4))
    ds = box_count_dimension(sierpinski(3000, seed=1))
    assert dk == dk and ds == ds
    delta = abs(dk - ds)
    assert delta >= 0.0


def test_forge_placeholder_rescue_injects_when_missing(tmp_path):
    tools = tmp_path / "astra_tools"
    tools.mkdir()
    (tools / "fractals.py").write_text(
        "import numpy as np\n\ndef sierpinski(n=10, seed=0):\n"
        "    return np.zeros((n, 2))\n",
        encoding="utf-8",
    )

    class T(ChainExecutorMixin):
        pass

    inst = T()
    inst.brain = MagicMock()
    inst._root = str(tmp_path)
    # point resolve at tmp tools
    inst._resolve_astra_tools_dir = lambda: str(tools)

    body = (
        "<full updated source of fractals.py that KEEPS existing exports "
        "AND adds def koch_curve(...): with pure-numpy body>"
    )
    out = inst._try_forge_placeholder_rescue("astra_tools/fractals.py", body)
    assert out is not None
    assert "def koch_curve" in out
    assert "def sierpinski" in out
    ast.parse(out)


def test_forge_placeholder_rescue_returns_existing_when_present(tmp_path):
    tools = tmp_path / "astra_tools"
    tools.mkdir()
    src = (
        "import numpy as np\n\n"
        "def koch_curve(order=4, scale=1.0):\n"
        "    return np.zeros((10, 2))\n"
    )
    (tools / "fractals.py").write_text(src, encoding="utf-8")

    class T(ChainExecutorMixin):
        pass

    inst = T()
    inst.brain = MagicMock()
    inst._root = str(tmp_path)
    inst._resolve_astra_tools_dir = lambda: str(tools)

    out = inst._try_forge_placeholder_rescue(
        "astra_tools/fractals.py",
        "<full updated source adding def koch_curve>",
    )
    assert out is not None
    assert "def koch_curve" in out


def test_forge_body_is_placeholder_detects_angle_brackets():
    class T(ChainExecutorMixin):
        pass

    inst = T()
    assert inst._forge_body_is_placeholder(
        "<full updated source of fractals.py>"
    )
    assert not inst._forge_body_is_placeholder(
        "import numpy as np\ndef foo():\n    return 1\n"
    )


def test_live_api_manifest_lists_koch():
    from dream_prompts import build_astra_tools_api_manifest

    m = build_astra_tools_api_manifest("astra_tools")
    assert "koch_curve" in m
