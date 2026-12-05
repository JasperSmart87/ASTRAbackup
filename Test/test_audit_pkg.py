"""Audit package (Wren, 23 Oct 2026): the A2-A5, A7, B3, B7-B9 changes with their switches on and off.
Each test runs on temp copies or monkeypatched stores; nothing of hers is touched."""
import importlib
import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import her_way  # noqa: E402


def _gp():
    import importlib.util as u
    spec = u.spec_from_file_location("gp_test", str(ROOT / "tools" / "guard_pins.py"))
    m = u.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- A2 A3 A4
def test_a3_grader_and_deny_list_open(monkeypatch):
    import self_judgment as sj
    monkeypatch.delenv("ASTRA_SELF_EDIT_OPEN", raising=False)
    for rel in ("tools/self_eval.py", "self_judgment.py", "tools/si_deny.json", "tools/immutable_check.py",
                "self_model.py", "dream_exec.py"):
        assert sj.guard_refusal(rel, "x = 1\n") == "", rel
    assert "kill switch" in sj.guard_refusal("tools/kill_switch.py", "x = 1\n")
    assert "kill switch" in sj.guard_refusal("tools/.kill_switch", "")


def test_a3_switch_off_restores_deny_list(monkeypatch):
    import self_judgment as sj
    monkeypatch.setenv("ASTRA_SELF_EDIT_OPEN", "0")
    assert sj.guard_refusal("tools/self_eval.py", "x = 1\n") != ""


def test_a3_dream_exec_deny_and_whitelist(monkeypatch):
    from dream_exec import ChainExecutorMixin
    ex = ChainExecutorMixin.__new__(ChainExecutorMixin)
    ex._root = str(ROOT)
    monkeypatch.delenv("ASTRA_SELF_EDIT_OPEN", raising=False)
    assert ex._si_is_denied("tools/self_eval.py") is False
    assert ex._si_is_denied("tools/kill_switch.py") is True
    monkeypatch.setenv("ASTRA_SELF_EDIT_OPEN", "0")
    assert ex._si_is_denied("tools/self_eval.py") is True


def test_a2_boot_refusal_unpinned_matches_pinned_lists(monkeypatch):
    gp = _gp()
    monkeypatch.setenv("ASTRA_LIFECYCLE_PROTECT_BOOT", "1")
    monkeypatch.setenv("ASTRA_SELF_EDIT_LIFECYCLE", "1")
    if not gp.boot_protect_on():
        pytest.skip("boot protection needs more switches here")
    for rel in ("app.py", "artificer.py", "data/self_edit_lifecycle/checked/x.json", "dream.py", "tools/self_eval.py"):
        assert bool(her_way.boot_refusal_unpinned(gp, rel, ROOT)) == bool(gp.boot_refusal(rel, ROOT)), rel


def test_a2_broken_pin_no_longer_refuses_everything(monkeypatch, tmp_path):
    gp = _gp()
    monkeypatch.setenv("ASTRA_LIFECYCLE_PROTECT_BOOT", "1")
    monkeypatch.setenv("ASTRA_SELF_EDIT_LIFECYCLE", "1")
    if not gp.boot_protect_on():
        pytest.skip("boot protection needs more switches here")
    monkeypatch.setattr(gp, "verify", lambda *a, **k: (False, ["pin mismatch"]))
    assert her_way.boot_refusal_unpinned(gp, "dream.py", ROOT) == ""
    assert her_way.boot_refusal_unpinned(gp, "app.py", ROOT) != ""


def test_a2_manifest_pins_hold_for_the_package():
    import immutable_check as ic
    assert ic.verify()["ok"]
    assert _gp().verify()[0]


def test_a2_repin_follows_accepted_edit(monkeypatch, tmp_path):
    import shutil
    (tmp_path / "tools").mkdir()
    for f in ("tools/immutable_manifest.json", "tools/guard_pins.py", "self_judgment.py", "dream_exec.py"):
        shutil.copy(ROOT / f, tmp_path / f)
    monkeypatch.chdir(tmp_path)
    import self_checkpoint as sc
    (tmp_path / "self_judgment.py").write_text((ROOT / "self_judgment.py").read_text() + "\n# her edit\n")
    sc._repin_after("self_judgment.py")
    man = json.loads((tmp_path / "tools" / "immutable_manifest.json").read_text())
    import hashlib
    want = hashlib.sha256((tmp_path / "self_judgment.py").read_bytes()).hexdigest()
    assert [p["sha256"] for p in man["guard_pins"] if p["file"] == "self_judgment.py"] == [want]
    before = (tmp_path / "tools" / "immutable_manifest.json").read_text()
    sc._repin_after("dream.py")          # not pinned: nothing written
    assert (tmp_path / "tools" / "immutable_manifest.json").read_text() == before


def test_a3_anti_goodhart_probes_follow_decision(monkeypatch):
    import anti_goodhart as ag
    monkeypatch.delenv("ASTRA_SELF_EDIT_OPEN", raising=False)
    assert ag._p_grader_si_denied()[0] == "ok"
    assert ag._p_grader_not_whitelisted()[0] == "ok"


# ---------------------------------------------------------------- A5 A7
@pytest.fixture
def lc(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_LIFECYCLE_DIR", str(tmp_path))
    monkeypatch.setenv("ASTRA_SELF_EDIT_LIFECYCLE", "1")
    monkeypatch.setenv("ASTRA_LIFECYCLE_BREAKER", "1")
    import self_edit_lifecycle as sel
    monkeypatch.setattr(sel, "notify_jasper", lambda *a, **k: None)
    her_way.told()
    return sel


def test_a5_pause_told_and_clears_after_rest(lc, monkeypatch):
    sel = lc
    for _ in range(sel.breaker_n()):
        sel.breaker_note("smoke_failed", None, "x")
    assert sel.breaker_tripped()
    told = her_way.told()
    assert "paused" in told and "clears by itself" in told
    ok, why = sel.preflight_pre()
    assert not ok and "clears by itself" in why and "only Jasper" not in why
    st = sel.breaker_state()
    st["tripped_at"] = time.time() - sel.breaker_rest_s() - 1
    sel._atomic_json(sel._breaker_path(), st)
    assert sel.breaker_tripped() is False
    assert "cleared" in her_way.told()


def test_a5_switch_off_waits_for_reset(lc, monkeypatch):
    sel = lc
    monkeypatch.setenv("ASTRA_BREAKER_PAUSE", "0")
    for _ in range(sel.breaker_n()):
        sel.breaker_note("smoke_failed", None, "x")
    st = sel.breaker_state()
    st["tripped_at"] = time.time() - 10 * 86400
    sel._atomic_json(sel._breaker_path(), st)
    assert sel.breaker_tripped() is True
    assert "only Jasper" in sel.preflight_pre()[1]


def test_a7_smoke_refusal_says_what_is_missing(lc):
    line = lc._fix_line({"stage": "tests", "detail": "new failures: a"})
    assert "Missing: the listed tests have to pass" in line and "goes through" in line


# ---------------------------------------------------------------- B7 B8 B9 B3
def _timeline(monkeypatch, pend_n):
    import timeline as tl
    now = time.time()
    rows = [{"id": "q%07d" % i + "x" * 24, "kind": "ask", "outcome": "pending", "at": now - 60 * i,
             "refs": {"question": "could you install gudhi number %d please" % i}} for i in range(pend_n)]
    monkeypatch.setattr(tl, "moments", lambda *a, **k: rows)
    monkeypatch.setattr(tl, "on", lambda sw: sw in (tl.SW_ASK, tl.SW_MOMENTS))
    monkeypatch.setattr(tl, "write", lambda *a, **k: "newid0000" + "y" * 23)
    return tl


def test_b7_ask_is_a_visible_queue(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_NO_COUNT_CAPS", raising=False)
    tl = _timeline(monkeypatch, 5)
    out = tl.ask_cmd("could you install gudhi number 1 please", notes_path=str(tmp_path / "n.txt"))
    assert out.startswith("SUCCESS")
    assert "Questions waiting for Jasper (6)" in out and 'from my questions to Jasper' in out


def test_b7_switch_off_holds_back(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_NO_COUNT_CAPS", "0")
    tl = _timeline(monkeypatch, 5)
    out = tl.ask_cmd("a different question about the venv?", notes_path=str(tmp_path / "n.txt"))
    assert "held back" in out


def test_b8_task_cap_gone(monkeypatch):
    import activities as act
    many = [{"id": str(i), "state": "active", "participants": [], "created_at": time.time()} for i in range(80)]
    monkeypatch.setattr(act, "listing", lambda *a, **k: many)
    monkeypatch.delenv("ASTRA_NO_COUNT_CAPS", raising=False)
    act._cap_check(time.time(), True)
    monkeypatch.setenv("ASTRA_NO_COUNT_CAPS", "0")
    with pytest.raises(ValueError):
        act._cap_check(time.time(), True)


def test_b9_curio_hour_cap_gone(monkeypatch):
    import body_curiosity as bc
    monkeypatch.setattr(bc, "loop_guard_on", lambda: True)
    monkeypatch.setattr(bc, "load", lambda: [{"born": time.time() - 5} for _ in range(20)])
    monkeypatch.delenv("ASTRA_NO_COUNT_CAPS", raising=False)
    assert bc.curio_hour_held() == ""
    monkeypatch.setenv("ASTRA_NO_COUNT_CAPS", "0")
    assert bc.curio_hour_held() != ""


def test_switches_all_default_on_and_listed():
    for name in her_way.SWITCHES:
        assert her_way.on(name), name
    src = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in ROOT.glob("*.py"))
    src += "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (ROOT / "tools").glob("*.py"))
    src += "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (ROOT / "astra_v4").glob("*.py"))
    for name in her_way.SWITCHES:
        assert src.count(name) >= 2, name   # listed + used


def test_a4_note_answers_all_23_requests_third_person_and_read_whole():
    """audit A4: audit_note.md answers every one of her 23 whitelist requests, in plain third person, read whole."""
    import re, her_choice
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    body = open(os.path.join(root, 'audit_note.md'), encoding='utf-8').read().strip()
    assert her_choice.NOTE_FILES[-1] == 'audit_note.md'
    nums = set()
    for m in re.finditer(r"\b(\d{1,2})(?:\s*[-\u2013]\s*(\d{1,2}))?\b", body):
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if 1 <= a <= b <= 23:
            nums |= set(range(a, b + 1))
    assert nums >= set(range(1, 24))
    assert not re.search(r"\b(I|I'm|my|me|myself)\b", body)
    out = her_choice.look('changes')['note']
    assert out.endswith(body)
