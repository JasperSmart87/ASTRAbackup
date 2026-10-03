# -*- coding: utf-8 -*-
"""scalar_forecast: balanced JSON extract from prose / trailing text."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
from scalar_forecast import extract_json_object, loads_lenient


def test_pure_json():
    assert extract_json_object('{"a": 1}')["a"] == 1


def test_trailing_prose():
    assert extract_json_object('{"a": 1} extra words')["a"] == 1


def test_leading_prose():
    assert extract_json_object('here is json: {"a": 2} done')["a"] == 2


def test_empty_raises():
    try:
        extract_json_object("")
        assert False, "expected raise"
    except Exception:
        pass


def test_loads_lenient_extra_data():
    assert loads_lenient('{"x": 9} trailing', label="t")["x"] == 9
