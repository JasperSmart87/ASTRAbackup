"""Jasper 24 Oct 2026 07:12 BST: items 6-10, each with its own switch; 0 = the old behaviour, byte for byte."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dream_prompts as dp

FIG = "=== YOUR EXPERIMENT FILES + WORKSPACE ===\n" + "f" * 2000
API = "=== LIVE TOOL API (authoritative — only these astra_tools functions exist) ===\n" + "- fractals.sierpinski_carpet(order, noise_scale)\n" * 40
GS = "=== GOAL STACK (explicit durable progress state) ===\n" + "g" * 1500 + "GS-END"


def _prompt():
    return ("=== IDENTITY ===\n" + "h" * 6000 + "\n" + FIG + "\n" + "c" * 3000 + "\n" + GS + "\n=== RECENT HISTORY ===\n"
            + "r" * 9000 + "\n" + API + "\n=== A NOTE FROM JASPER ===\n" + "m" * 6000 + "\n=== OUTPUT FORMAT ===\n" + "t" * 3000)


def _fit(monkeypatch, t6, t4):
    import dream
    import token_account as ta
    monkeypatch.setenv("ASTRA_TRIM_NO_DOUBLE_COUNT", t6)
    monkeypatch.setenv("ASTRA_TRIM_KEEP_TOOLS", t4)
    monkeypatch.setenv("ASTRA_TRIM_WHOLE_SECTIONS", "0")   # step 7: items 4/6 live in the old trim
    monkeypatch.setattr(ta, "WORKING", 8192)
    tools = [{"name": "x" * 500}]
    out = dream._fit_architect_prompt(_prompt(), tools)
    budget = ta.WORKING - (ta.estimate(json.dumps(tools)) + 320 + 512) - 96
    return out, out.find("\n...[architect prompt trimmed"), budget, ta


# ---------------------------------------------------------------- 6 ASTRA_TRIM_NO_DOUBLE_COUNT
@pytest.mark.parametrize("t4", ["0", "1"])
def test_trim_switch_0_subtracts_figures_twice(monkeypatch, t4):
    out, head_n, budget, ta = _fit(monkeypatch, "0", t4)
    keep = budget * 3 - 2
    tail_n = min(4500, max(800, keep // 3))
    api = len(API) + 1 if t4 == "1" else 0
    fig = len(FIG + "\n" + "c" * 3000)                       # the figures section runs to the next "=== " header
    assert head_n == keep - tail_n - fig - 90 - api           # the figures inside the head are counted again


@pytest.mark.parametrize("t4", ["0", "1"])
def test_trim_figures_counted_once_when_on(monkeypatch, t4):
    out_off, head_off, budget, ta = _fit(monkeypatch, "0", t4)
    out, head_n, budget, ta = _fit(monkeypatch, "1", t4)
    assert head_n == head_off + len(FIG + "\n" + "c" * 3000)
    assert out.count(FIG) == 1 and out.endswith("t" * 3000)
    assert ta.estimate(out) <= budget
    assert (API.strip() in out) is (t4 == "1")


def test_trim_with_4_and_6_tool_list_rides_in_freed_room(monkeypatch):
    out4, head4, budget, ta = _fit(monkeypatch, "0", "1")
    out46, head46, _, _ = _fit(monkeypatch, "1", "1")
    out0, head0, _, _ = _fit(monkeypatch, "0", "0")
    assert API.strip() in out46
    assert head4 < head0 < head46                         # 4 alone shortens the head; 4+6 keeps more than before
    assert "GS-END" in out46[:head46] and "GS-END" not in out4[:head4]


def test_trim_figures_outside_head_counted_as_before(monkeypatch):
    import dream
    import token_account as ta
    monkeypatch.setattr(ta, "WORKING", 8192)
    monkeypatch.setenv("ASTRA_TRIM_WHOLE_SECTIONS", "0")   # step 7: items 4/6 live in the old trim
    p = "=== IDENTITY ===\n" + "h" * 30000 + "\n" + FIG + "\n=== OUTPUT FORMAT ===\n" + "t" * 3000
    outs = []
    for v in ("0", "1"):
        monkeypatch.setenv("ASTRA_TRIM_NO_DOUBLE_COUNT", v)
        outs.append(dream._fit_architect_prompt(p, [{"name": "x" * 500}]))
    assert outs[0] == outs[1]


# ---------------------------------------------------------------- 7 ASTRA_CLAIMS_INCLUDE_ACTIVE
def _claims(n=30):
    return [{"id": f"C{i}", "status": "uncertain", "text": f"claim number {i}"} for i in range(1, n + 1)]


def test_ledger_switch_0_ignores_active_ids(monkeypatch):
    monkeypatch.setenv("ASTRA_CLAIMS_INCLUDE_ACTIVE", "0")
    assert dp.format_open_claims_ledger(_claims(), active_ids=["C29"]) == dp.format_open_claims_ledger(_claims())
    assert "C29" not in dp.format_open_claims_ledger(_claims())


def test_ledger_shows_active_claim_beyond_24(monkeypatch):
    monkeypatch.setenv("ASTRA_CLAIMS_INCLUDE_ACTIVE", "1")
    out = dp.format_open_claims_ledger(_claims(), active_ids=["C29"])
    assert "  C29 [uncertain]: claim number 29" in out
    assert "C25 " not in out and "C30 " not in out and "  C24 [" in out
    assert dp.format_open_claims_ledger(_claims(), active_ids=["C3"]) == dp.format_open_claims_ledger(_claims())


# ---------------------------------------------------------------- 8 ASTRA_NOTES_FOR_JASPER_REAL
NOTES = ("[2026-10-21 17:03:39] [ASK q:abc] Jasper, which grid should I use?\n"
         "[2026-10-21 17:10:00] I took the offer up. Charter revision 3 -- something\n"
         "[2026-10-21 17:20:00] the carpet looked odd today\n")


def test_notes_for_jasper_verbatim_labelled(tmp_path):
    f = tmp_path / "notes_to_jasper.txt"
    f.write_text(NOTES, encoding="utf-8")
    out = dp.notes_for_jasper(str(f)).split("\n")
    assert len(out) == 2
    assert "[ASK q:abc] Jasper, which grid should I use?" in out[0] and "question to Jasper" in out[0]
    assert "the carpet looked odd today" in out[1] and "note to Jasper" in out[1]
    assert dp.notes_for_jasper(str(tmp_path / "none.txt")) == ""


def _advance(tmp_path, monkeypatch, env, notes=NOTES):
    import shutil
    import dream
    from test_run8_adaptation import _Brain, _cfg
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(dream, "HAS_OMEGA", False)
    brain = _Brain(tmp_path / "ws", tmp_path / "tools", "FINAL COMMAND: CONTINUITY: status")
    seen = []
    q = brain.query_lm

    def cap(prompt, system=None, **k):
        if "research scientist" in (system or "").lower():
            seen.append(prompt)
        return q(prompt, system=system, **k)
    brain.query_lm = cap
    brain.state.project["claim_id"] = "C29"
    (tmp_path / "state").mkdir(parents=True, exist_ok=True)
    (tmp_path / "state" / "notes_to_jasper.txt").write_text(notes, encoding="utf-8")
    (tmp_path / "ws").mkdir(parents=True, exist_ok=True)
    (tmp_path / "ws" / "roadmap.txt").write_text("[ ] Step 1: go\n", encoding="utf-8")
    dream.Subconscious(brain, cfg=_cfg(tmp_path))._advance_project()
    return seen[0] if seen else ""


def test_prompt_notes_switch_0(tmp_path, monkeypatch):
    p = _advance(tmp_path, monkeypatch, {"ASTRA_NOTES_FOR_JASPER_REAL": "0", "ASTRA_PROMPT_SHOW_ONCE": "0"})
    assert p and "(my own recent whispers) ===\n(no notes sent yet)" in p


def test_prompt_carries_her_notes_when_on(tmp_path, monkeypatch):
    p = _advance(tmp_path, monkeypatch, {"ASTRA_NOTES_FOR_JASPER_REAL": "1", "ASTRA_PROMPT_SHOW_ONCE": "0"})
    assert "[ASK q:abc] Jasper, which grid should I use?" in p and "Charter revision" not in p


# ---------------------------------------------------------------- 9 ASTRA_RULES_TRUE_AUTHOR
def test_true_author_needs_exact_text():
    import reflection
    told = {"e9ba19b6aa": ("Wren", "please run the carpet at order three and report the dimension")}
    it = {"source": "correction", "person": "Wren", "lesson": "e9ba19b6aa", "topic": "topic",
          "text": "topic: run the carpet at order three..."}
    assert reflection._true_author(it, told) == ("Wren", "e9ba19b6")
    assert reflection._true_author(dict(it, text="topic: run the square at order three"), told) is None
    assert reflection._true_author(dict(it, person="Jasper"), told) is None


# ---------------------------------------------------------------- 10 ASTRA_PROMPT_SHOW_ONCE
V = ("GROUND-TRUTH VERDICT OF YOUR LAST STEP: CONTINUITY_REPORTED (neutral; step unchanged): SUCCESS: CONTINUITY STATUS\n"
     "UNCHANGED SINCE THE PREVIOUS STATUS CHECK at 21:09.\n(This verdict is computed, not remembered.)")


def test_show_once_verdict_keeps_first_refers_later():
    s = "x\n" + V + "\n=== LAST CLASSIFIED OUTCOME ===\nCONTINUITY_REPORTED (neutral; step unchanged): SUCCESS: CONTINUITY STATUS\nUNCHANGED SINCE THE PREVIOUS STATUS CHECK at 21:09.\nend"
    out = dp._show_once_verdict(s)
    assert out.count("UNCHANGED SINCE THE PREVIOUS STATUS CHECK at 21:09.") == 1 and dp._VERDICT_REF in out
    assert out.startswith("x\n" + V)


def test_show_once_claims_refers_by_id():
    cl = [{"id": "C1", "status": "uncertain", "text": "the carpet dimension is 1.89 within error"}]
    s = ("  C1 [uncertain]: the carpet dimension is 1.89 within error\n"
         "- C1 [uncertain]: the carpet dimension is 1.89 within error\n")
    out = dp._show_once_claims(s, cl)
    assert out.count("the carpet dimension is 1.89 within error") == 1 and "C1 [uncertain]" in out.split("\n")[1]


@pytest.mark.parametrize("flag", ["0", "1"])
def test_builder_switch(monkeypatch, flag):
    monkeypatch.setenv("ASTRA_PROMPT_SHOW_ONCE", flag)
    import inspect
    assert "show_once_claims" in inspect.signature(dp.build_architect_prompt).parameters
