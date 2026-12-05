# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN13: shrink skip on failed exp; ; for refuse; vision defaults."""
from __future__ import annotations

import json
from pathlib import Path

from command_model import preflight_command
from artificer import Artificer


def test_semicolon_for_refused_at_preflight(monkeypatch):
    # The refusal is today's default. With ASTRA_EXP_AUTO_REPAIR=1 the same body is repaired instead (tests/test_round164.py).
    monkeypatch.delenv("ASTRA_EXP_AUTO_REPAIR", raising=False)
    r = preflight_command(
        "EXPERIMENT: scale | results = []; for n in (1,2): print(n)",
        workspace="astra_workspace",
    )
    assert not r.ok
    assert "comprehension" in (r.reason or r.brief() or "").lower() or "for" in (
        r.reason or ""
    ).lower()


def test_comprehension_scale_allowed_at_preflight():
    r = preflight_command(
        "EXPERIMENT: scale | from astra_tools.fractals import sierpinski, "
        "box_count_dimension; dims = [box_count_dimension(sierpinski(n)) "
        "for n in (10000, 20000, 40000)]; print(dims)",
        workspace="astra_workspace",
    )
    assert r.ok, r.reason or r.brief()


def _bare_art(ws: Path):
    """Minimal stand-in: only methods under test."""
    a = Artificer.__new__(Artificer)
    a.workspace = str(ws)
    return a


def test_shrink_guard_skips_failed_artifact(tmp_path):
    ws = tmp_path / "ws"
    exp = ws / "paper" / "experiments"
    art = ws / "paper" / "artifacts"
    exp.mkdir(parents=True)
    art.mkdir(parents=True)
    old = "x" * 500 + "\nfrom astra_tools.fractals import sierpinski\n"
    (exp / "exp_mandelbrot.py").write_text(old, encoding="utf-8")
    (art / "mandelbrot.json").write_text(
        json.dumps({"status": "failed", "run_output": "Traceback FAILED"}),
        encoding="utf-8",
    )
    a = _bare_art(ws)
    assert a._write_target_last_run_failed(
        "paper/experiments/exp_mandelbrot.py", old
    )
    err = a._check_write_preservation(
        "paper/experiments/exp_mandelbrot.py", old, "print(1)\n"
    )
    assert err is None  # shrink allowed when last run failed


def test_shrink_guard_still_blocks_good_file(tmp_path):
    ws = tmp_path / "ws"
    exp = ws / "paper" / "experiments"
    art = ws / "paper" / "artifacts"
    exp.mkdir(parents=True)
    art.mkdir(parents=True)
    old = "print('ok')\n" + ("# pad\n" * 80)
    (exp / "exp_good.py").write_text(old, encoding="utf-8")
    (art / "good.json").write_text(
        json.dumps({"status": "success", "run_output": "=== RUN ok ===\nSTDOUT:\n1"}),
        encoding="utf-8",
    )
    a = _bare_art(ws)
    err = a._check_write_preservation(
        "paper/experiments/exp_good.py", old, "print(1)\n"
    )
    assert err is not None
    assert "smaller" in err.lower()


def test_vision_defaults_gpu_in_bat():
    bat = Path("run_astra.bat").read_text(encoding="utf-8", errors="replace")
    assert "ASTRA_VISION_DEVICE=cuda" in bat
    assert "ASTRA_VISION_EVICT_ARCHITECT=1" in bat
    assert "ASTRA_VISION_TIMEOUT_S" in bat


def test_last_action_budget_config():
    from config import CONFIG
    assert int(CONFIG.dream.max_last_action_chars) <= 2500
