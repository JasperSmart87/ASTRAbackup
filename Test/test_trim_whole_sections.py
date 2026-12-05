"""Step 7 (Wren, 24 Oct 2026): ASTRA_TRIM_WHOLE_SECTIONS + ASTRA_ARCH_OUT_FLOOR. 0 = the old trim."""
import json
import re

import pytest

API = "=== LIVE TOOL API (authoritative — only these astra_tools functions exist) ===\n" + "- fractals.box_count_dimension(points)\n" * 40
TAIL = ("=== A NOTE FROM JASPER ===\nsleep well\n=== NOTES YOU'VE LEFT FOR JASPER (my own recent whispers) ===\n(no notes)\n"
        "=== THE COMPASS — my value gate ===\n" + "c" * 800 + "\n=== OUTPUT FORMAT ===\n" + "t" * 3000)


def _prompt(history=9000):
    return ("=== IDENTITY ===\n" + "h" * 6000 + "\n=== YOUR EXPERIMENT FILES + WORKSPACE ===\n" + "f" * 2000 + "\n"
            + "=== GOAL STACK ===\n" + "g" * 1500 + "\n=== RECENT HISTORY ===\n"
            + "".join(f"Step {i}: result line {i} " + "r" * 80 + "\n" for i in range(history // 100)) + API + "\n" + TAIL)


def _headers(t):
    return [h for h in re.findall(r"(?m)^=== [^\n]*", t) if not h.startswith("=== RUN ")]


def _fit(monkeypatch, p, on="1", floor=None, working=8192):
    import dream
    import token_account as ta
    monkeypatch.setattr(ta, "WORKING", working)
    monkeypatch.setenv("ASTRA_TRIM_WHOLE_SECTIONS", on)
    if floor is not None:
        monkeypatch.setenv("ASTRA_ARCH_OUT_FLOOR", str(floor))
    return dream._fit_architect_prompt(p, None), ta


@pytest.mark.parametrize("history", [3000, 9000, 20000])
def test_whole_sections_once_or_marked(monkeypatch, history):
    p = _prompt(history)
    out, ta = _fit(monkeypatch, p)
    assert ta.estimate(out) <= ta.WORKING - max(832, 1280) - 96
    assert out.count("=== LIVE TOOL API") == 1 and "architect prompt trimmed to the working context" not in out
    for h in _headers(p):
        title = h.strip("= ").split(" (")[0].split(" — ")[0]
        assert out.count(h) == 1 or ("[cut: " in out and title in out), h
    for keep in ("=== A NOTE FROM JASPER", "=== NOTES YOU'VE LEFT FOR JASPER", "=== THE COMPASS", "=== OUTPUT FORMAT"):
        assert keep in out
    assert out.endswith("t" * 3000)


def test_answer_floor_leaves_room(monkeypatch):
    out, ta = _fit(monkeypatch, _prompt(9000), floor=1280)
    assert ta.WORKING - 16 - ta.estimate(out) - 4 >= 1280


def test_fits_already_unchanged(monkeypatch):
    p = _prompt(300)
    out, _ = _fit(monkeypatch, p, working=16384)
    assert out == p


def test_switch_0_is_the_old_trim(monkeypatch):
    out, _ = _fit(monkeypatch, _prompt(9000), on="0")
    assert "\n...[architect prompt trimmed to the working context]...\n" in out
