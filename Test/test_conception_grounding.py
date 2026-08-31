"""Finding 3 (2026-07-27e): project conception must see the live tool API.

The agenda is born blind when init prompts seed Collatz/Goldbach/SymPy or
ungrounded fascinations (biophilic engagement) without listing astra_tools.
"""
from __future__ import annotations

import inspect
import os
import re

import dream_prompts as dp
from dream_prompts import (
    build_astra_tools_api_manifest,
    humans_needed_veto,
    uncomputable_topic_veto,
)


def test_live_api_manifest_lists_real_instruments():
    m = build_astra_tools_api_manifest("astra_tools")
    assert "LIVE TOOL API" in m
    assert "sierpinski" in m or "box_count_dimension" in m
    assert "compute_betti" in m or "dominant_b0" in m


def test_biophilic_engagement_project_is_vetoed():
    """The exact live failure mode from the 27e run must not pass the backstop."""
    q = (
        "the fractal dimension of user engagement patterns in virtual "
        "biophilic educational environments"
    )
    assert humans_needed_veto(q) is not None or uncomputable_topic_veto(q) is not None
    assert uncomputable_topic_veto(q) in (
        "biophilic",
        "user engagement",
        "engagement patterns",
        "educational environments",
        "virtual biophilic",
    ) or humans_needed_veto(q) is not None


def test_computable_topology_question_passes_vetoes():
    q = (
        "Does b0 of a unit-square Poisson point cloud drop monotonically "
        "as connection radius increases?"
    )
    assert humans_needed_veto(q) is None
    assert uncomputable_topic_veto(q) is None


def test_artificer_conceive_prompt_embeds_live_api_not_number_theory_seeds():
    from artificer import Artificer

    src = inspect.getsource(Artificer.conceive_new_project)
    assert "build_astra_tools_api_manifest" in src
    assert "_tools_manifest" in src
    low_src = src.lower()
    # Old positive seed list must be gone
    assert "ideas: numerical analysis of a conjecture" not in low_src
    assert "prime-pattern discovery" not in low_src
    # Constraints must ban uncomputable attractors and list tools
    assert "bad:" in low_src
    assert "biophilic" in low_src
    assert "engagement" in low_src
    assert "falsifiable" in low_src or "experiment" in low_src



def test_dream_synthesis_and_hobby_seed_from_tools():
    dream_src = open("dream.py", encoding="utf-8", errors="replace").read()
    # Fascination path
    assert "Spontaneous Fascination Engine" in dream_src
    assert dream_src.count("build_astra_tools_api_manifest") >= 2  # hobby + synth + harness
    assert "biophilic" in dream_src.lower()  # explicit avoid in hobby or synth
    # Synthesis init must carry live_tool_api
    assert "live_tool_api" in dream_src
    assert "LIVE TOOL API" in dream_src


def test_conceive_rerolls_uncomputable_llm_output(tmp_path, monkeypatch):
    """If the model invents biophilic engagement, veto forces a computable title."""
    from unittest.mock import MagicMock
    from artificer import Artificer
    from config import CONFIG

    # Isolate paths
    ws = tmp_path / "ws"
    tools = tmp_path / "tools"
    arch = tmp_path / "arch"
    ws.mkdir()
    tools.mkdir()
    arch.mkdir()
    # Minimal real tool so manifest is non-empty
    (tools / "fractals.py").write_text(
        "def sierpinski(n_points=100, seed=0):\n    return None\n"
        "def box_count_dimension(points, k_min=1, k_max=5):\n    return 1.5\n",
        encoding="utf-8",
    )

    llm = MagicMock()
    llm.query.side_effect = [
        "Biophilic Engagement Fractals: measure user engagement in VR",
        "Still about user engagement patterns in classrooms",
    ]
    vessel = MagicMock()
    vessel.search_memory.return_value = "fascination about gardens"
    state = MagicMock()
    state.get_ego.return_value = "I am Astra."
    state.load_project.return_value = {"title": "Old_Project"}
    saved = {}

    def _save(**kw):
        saved.update(kw)

    state.save_project.side_effect = _save

    art = Artificer(llm=llm, vessel=vessel, state=state, cfg=CONFIG)
    art.workspace = str(ws)
    art.tools_dir = str(tools)
    art.archives_dir = str(arch)

    result = art.conceive_new_project("fresh mathematical direction please")
    assert "SUCCESS" in result
    title = saved.get("title", "")
    assert title, saved
    assert humans_needed_veto(title) is None
    assert uncomputable_topic_veto(title) is None
    assert "engagement" not in title.lower()
    assert "biophilic" not in title.lower()
    # Default or accepted reroll must be computable topology/fractal-ish
    assert any(
        k in title.lower()
        for k in ("betti", "b0", "fractal", "point cloud", "radius", "topology", "graph")
    ) or "Poisson" in title or "geometric" in title.lower()
