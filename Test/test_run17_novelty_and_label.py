# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN17: novelty grades executed cmd; RECORD free; label; auto-tick."""
from __future__ import annotations

from pathlib import Path

from novelty_reward import reward_clamp_for, is_known_result, KNOWN_RESULT_REWARD
from dream_exec import collect_experiment_static_issues
from test_novelty_reward import receipt_result


def test_record_never_known_result_clamp():
    series = (
        "SUCCESS: RECORD C1\n"
        "evidence: [1.571180698848357, 1.5896237697899804, 1.5901427045347636]"
    )
    hist = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: box_dimension_scaling | code "
        "-> SUCCESS EXPERIMENT_RAN STDOUT: [1.571, 1.589, 1.590]"
    ]
    # Proposed EXPERIMENT would clamp; executed RECORD must not.
    clamp_exp = reward_clamp_for(
        "EXPERIMENT: box_dimension_scaling | print(1)",
        series,
        hist,
    )
    # series has 3+ distinct floats → is_known_result False for EXPERIMENT too
    # Use single known number for EXPERIMENT path
    command = "EXPERIMENT: sierpinski | print(box_dim=1.5899)"
    current, prior = receipt_result(command, "box_dim=1.5899")
    clamp_exp_single = reward_clamp_for(command, current, [prior])
    assert clamp_exp_single is not None
    assert clamp_exp_single[0] == "known_result"

    clamp_rec = reward_clamp_for(
        "RECORD: C1 | [1.571180698848357, 1.5896237697899804, 1.5901427045347636] | experiment",
        series,
        hist,
    )
    assert clamp_rec is None


def test_series_not_known_result():
    series = "[1.571180698848357, 1.5896237697899804, 1.5901427045347636]"
    hist = ["prior box_dim=1.5899", "SUCCESS 1.585"]
    assert is_known_result(series, hist) is False


def test_activate_grades_executed_command():
    src = Path("activate.py").read_text(encoding="utf-8")
    assert "_last_executed_command" in src
    assert "_set_exec" in src
    assert "ADVICE_FOR_GROK_RUN17" in src
    # clamp uses executed, not only proposed
    assert "_executed" in src
    assert "reward_clamp_for(\n                _executed" in src or (
        "reward_clamp_for(" in src and "_executed" in src
    )


def test_label_mismatch_mandelbrot_sierpinski():
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension; "
        "pts = sierpinski(40000); dim = box_count_dimension(pts); "
        "print(f'mandelbrot_box_dimension={dim:.4f}')"
    )
    issues = collect_experiment_static_issues(body)
    blob = "\n".join(issues).lower()
    assert "mandelbrot" in blob
    assert "sierpinski" in blob


def test_label_match_ok():
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension; "
        "pts = sierpinski(40000); dim = box_count_dimension(pts); "
        "print(f'sierpinski_box_dimension={dim:.4f}')"
    )
    issues = collect_experiment_static_issues(body)
    assert not any("mandelbrot" in i.lower() for i in issues)
    assert not any("label" in i.lower() and "names" in i.lower() for i in issues)


def test_auto_tick_threshold_ge_5():
    src = Path("dream.py").read_text(encoding="utf-8")
    assert "best_score < 5" in src
    assert "weak topic match" in src
