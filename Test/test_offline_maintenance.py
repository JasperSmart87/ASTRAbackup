"""Offline maintenance uses pattern_aggregator.aggregate API."""
from __future__ import annotations
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (_ROOT / "pytest.ini").exists() and _ROOT != _ROOT.parent:
    _ROOT = _ROOT.parent


def test_dream_offline_block_uses_aggregate():
    src = (_ROOT / "dream.py").read_text(encoding="utf-8")
    assert "aggregate as _agg_off" in src or "from pattern_aggregator import aggregate" in src
    assert "ASTRA_OFFLINE_MAINTENANCE" in src
