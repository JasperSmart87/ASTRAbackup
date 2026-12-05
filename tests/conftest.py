# -*- coding: utf-8 -*-
"""Shared test isolation (build 160, Wren for Jasper).

receipt_self_check._default_log_dir falls back to the hard-coded live path C:\\Astra\\ASTRA-main\\logs. On her own PC the
unit tests therefore read the REAL astra.log, last_text_in() finds today's [TEXT IN], and every fixture row dated before
it is dropped as "a previous turn". Unit tests must never see the live log: point the default at an empty temp dir.
Tests that pass log_dir= explicitly are unaffected.
"""
import sys
import pytest


@pytest.fixture(autouse=True)
def _no_live_log_dir(tmp_path, monkeypatch):
    mod = sys.modules.get("receipt_self_check")
    if mod is not None and hasattr(mod, "_default_log_dir"):
        empty = tmp_path / "no_live_logs"
        empty.mkdir()
        monkeypatch.setattr(mod, "_default_log_dir", lambda: empty)
    yield
