"""Tests for guidance.py (ASTRA_GUIDANCE), sleep_facts.py (ASTRA_SLEEP_HONEST_FACTS) and the learn3 patches."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import guidance as g  # noqa: E402
import sleep_facts as sf  # noqa: E402


def R(rid, text, topic="tool", score=0.8, status="active"):
    return {"item_id": rid + "0000", "text": text, "topic": topic, "score": score, "helped": 3, "broken": 0,
            "status": status}


RULES = [
    R("aaaa1111", "read: when a web page fails twice, read a smaller part of it first", topic="read"),
    R("bbbb2222", "body: Your body is responsive: events were flowing, so my sense that it was not live was mistaken.",
      topic="body"),
    R("cccc3333", "astra: Hi Astra, it's Wren. A small tidy-up from Jasper about the web page you read"),
    R("dddd4444", "read: Wren here (testing for Jasper): please read this page https://x.y/z and tell me"),
]


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_GUIDANCE", "1")
    monkeypatch.setenv("ASTRA_GUIDANCE_DIR", str(tmp_path / "gd"))
    monkeypatch.delenv("ASTRA_GUIDANCE_CHARS", raising=False)
    yield


def test_off_is_silent(monkeypatch):
    monkeypatch.setenv("ASTRA_GUIDANCE", "0")
    assert g.block("the web page failed to read", rules=RULES) == ""
    assert g.handle_reply("ok [FORGET r:aaaa1111: stale]") == "ok [FORGET r:aaaa1111: stale]"


def test_relevant_rule_shown_quotes_never():
    b = g.block("that web page failed again, should I read it differently?", rules=RULES)
    assert "r:aaaa1111" in b and "GUIDANCE I KEEP" in b
    assert "cccc3333" not in b and "dddd4444" not in b and "Wren here" not in b
    assert len(b) <= 600


def test_char_limit_600():
    many = [R(f"e{i:03d}abcd", "read: web page read failed " + ("word%d " % i) * 30, topic="read") for i in range(20)]
    b = g.block("web page read failed", rules=many)
    assert len(b) <= 600


def test_body_rule_opt_in_then_accept():
    b = g.block("is my body live, are events flowing right now", rules=RULES)
    assert "PROPOSED body rule r:bbbb2222" in b and "[ACCEPT r:bbbb2222]" in b
    out = g.handle_reply("Yes it is live. [ACCEPT r:bbbb2222]", speaker="Jasper")
    assert out == "Yes it is live."
    b2 = g.block("is my body live, are events flowing right now", rules=RULES)
    assert "PROPOSED" not in b2 and "r:bbbb2222 (" in b2


def test_decline_hides_body_proposal_and_logs_reason():
    g.handle_reply("No. [DECLINE r:bbbb2222: I want to check it myself first]")
    assert "bbbb2222" not in g.block("is my body live, are events flowing right now", rules=RULES)
    rows = [json.loads(l) for l in open(g._log_path(), encoding="utf-8")]
    assert rows[-1]["event"] == "decline" and rows[-1]["deliberate"] is True
    assert rows[-1]["reason"] == "I want to check it myself first"


def test_override_logged_rule_still_shown_forget_hides():
    q = "that web page failed again, should I read it differently?"
    assert g.handle_reply("I'll read it whole anyway. [OVERRIDE r:aaaa1111: the page is short]") == \
        "I'll read it whole anyway."
    assert "r:aaaa1111" in g.block(q, rules=RULES)
    g.handle_reply("[FORGET r:aaaa1111]")
    assert "aaaa1111" not in g.block(q, rules=RULES)
    rows = [json.loads(l) for l in open(g._log_path(), encoding="utf-8")]
    assert rows[0]["event"] == "override" and rows[0]["reason"] == "the page is short"
    assert rows[1]["event"] == "forget" and rows[1].get("reason_missing") is True


def test_near_copy_dedupe_and_compact(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_GUIDANCE_DEDUPE", "1")
    old = ["Replace placeholder text with real arguments before running commands.",
           "Plot results to a png file and never call plt.show.",
           "Replace placeholder text in scripts with real arguments before executing them."]
    assert g.is_near_duplicate("Replace the placeholder text with real arguments before running scripts.", old)
    assert not g.is_near_duplicate("Measure the box-counting dimension at three scales.", old)
    p = tmp_path / "lessons_learned.txt"
    p.write_text("\n".join(old) + "\n", encoding="utf-8")
    dry = g.compact(str(p), str(tmp_path / "bk"))
    assert dry["before"] == 3 and dry["after"] == 2 and not dry["applied"]
    assert p.read_text(encoding="utf-8").count("\n") == 3
    res = g.compact(str(p), str(tmp_path / "bk"), apply=True)
    assert res["applied"] and (tmp_path / "bk" / "lessons_learned.txt").exists()
    kept = p.read_text(encoding="utf-8").splitlines()
    assert kept == [old[1], old[2]]          # the newest wording is kept


def test_dedupe_off_by_default(monkeypatch):
    monkeypatch.delenv("ASTRA_GUIDANCE_DEDUPE", raising=False)
    assert not g.is_near_duplicate("a b c", ["a b c"])


def test_sleep_facts_honest_when_trainer_not_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_HONEST_FACTS", "1")
    monkeypatch.setenv("ASTRA_SLEEP_TRAIN_8B_WORK", str(tmp_path))
    sf._CACHE.update(at=0.0, line="")
    s = sf.line(1000.0)
    assert "cannot train my weights on this machine yet" in s and "nothing chosen for me" in s
    (tmp_path / "trainer_ready.json").write_text(json.dumps({"ready": True}), encoding="utf-8")
    sf._CACHE.update(at=0.0, line="")
    assert "would also train my weights" in sf.line(2000.0)
    monkeypatch.setenv("ASTRA_SLEEP_HONEST_FACTS", "0")
    assert sf.line() == ""


def test_patched_files_compile_and_carry_switches():
    for fn, mark in (("brain.py", "import guidance as _gd2"), ("curator.py", "ASTRA_GUIDANCE_DEDUPE"),
                     ("dream.py", "def _tw_keep_heads"), ("tired_choice.py", "ASTRA_SLEEP_HONEST_FACTS")):
        p = os.path.join(ROOT, fn)
        if not os.path.exists(p):
            pytest.skip(fn + " not here")
        src = open(p, encoding="utf-8").read()
        assert mark in src
        compile(src, fn, "exec")


def test_strip_markers_does_not_log():
    assert g.strip_markers("Fine. [ACCEPT r:r08e10b0]") == "Fine."
    assert not os.path.exists(g._log_path())


def test_memory_agent_path_carries_guidance():
    p = os.path.join(ROOT, "memory_agent.py")
    b = os.path.join(ROOT, "brain.py")
    if not (os.path.exists(p) and os.path.exists(b)):
        pytest.skip("not in her tree")
    assert open(p, encoding="utf-8").read().count("evidence['my_guidance']") == 2
    src = open(b, encoding="utf-8").read()
    assert "user_text=user_text)" in src and "_gd4.handle_reply(memory_reply" in src and "strip_markers(sentence)" in src
