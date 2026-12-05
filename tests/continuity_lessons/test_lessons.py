"""Continuity-lessons batch tests (16 Oct 2026). Temp ledger, temp people
book and temp copies only (see conftest); no ASK delivery channel is live."""
import ast
import importlib
import json
import os
import sqlite3
import sys
import threading
import time

import pytest

# paths as in this folder's conftest (not imported by name: her tree has its own root conftest.py)
B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.environ.get("ASTRA_TEST_STAGED", os.path.join(B, "staged"))
if not os.path.isdir(STAGED):
    STAGED = LIVE
ORIG = os.path.join(B, "originals")


def load_original(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location("orig_" + name, os.path.join(ORIG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["orig_" + name] = mod
    spec.loader.exec_module(mod)
    return mod

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ON = ("ASTRA_TIMELINE_LESSONS", "ASTRA_TIMELINE_LESSON_RECALL", "ASTRA_TIMELINE_CHAT_FULL")


def _fx():
    with open(os.path.join(FIX, "koch_2336.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _tl():
    import timeline
    return timeline


def _join_bg(timeout=10.0):
    end = time.time() + timeout
    for t in list(threading.enumerate()):
        if t.name.startswith("timeline-"):
            t.join(max(0.1, end - time.time()))


def _rows(path):
    db = sqlite3.connect(str(path))
    try:
        return [json.loads(d) for (d,) in db.execute(
            "SELECT data FROM events WHERE dedup_key >= 'tl-moment:' AND dedup_key < 'tl-moment;' ORDER BY seq")]
    finally:
        db.close()


def _ask(tl, tdir, fx):
    r = tl.ask_cmd(fx["ask_question"] + " | " + fx["ask_blocked_on"], notes_path=os.path.join(tdir, "notes.txt"))
    assert r.startswith("SUCCESS"), r
    return r.split("q:")[1].split()[0]


def _architect_prompt(project, block):
    import dream_prompts as dp
    kw = dict(ego="I am Astra.", inquiry_question=project["title"], hypothesis=project["title"],
              open_questions="(none)", paper_block="(paper)", last_action_result="(none)",
              workspace_files="(files)", stagnation_line="", debugging_line="",
              meta_cognitive_block="", coping_block="", relevant_lessons="", history_block="(history)",
              relevant_tools="", user_voice="None", compass_block="")
    prompt = dp.build_architect_prompt(**kw)
    import timeline as tl
    return tl.inject_research(prompt, block)


def _func_from(path, name, ns):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), path, "exec"), ns)
    return ns[name]


# ------------------------------------------------------------------ files

NEED_ORIG = pytest.mark.skipif(not os.path.isdir(ORIG), reason="staging-folder check (no originals here)")


@NEED_ORIG
def test_staged_sit_on_current_live_files_and_compile():
    """originals\\ = the live files at staging time (sha256), and each staged
    file is that original plus this batch only."""
    sums = {}
    raw = open(os.path.join(ORIG, "SHA256SUMS.txt"), "rb").read()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    if True:
        for ln in text.splitlines():
            if ln.strip():
                h, n = ln.split()
                sums[n] = h
    import hashlib
    for name in ("timeline.py", "memory_agent.py"):
        o = open(os.path.join(ORIG, name), "rb").read()
        assert hashlib.sha256(o).hexdigest() == sums[name]
        s = open(os.path.join(STAGED, name), "rb").read()
        assert not s.startswith(b"\xef\xbb\xbf") and s.count(b"\r\n") == o.count(b"\r\n") == 0
        compile(s, name, "exec")
        assert len(s) > len(o)


# ------------------------------------------------------------------ switches off = old

@NEED_ORIG
def test_all_switches_off_is_exactly_the_original(temp_ledger, tdir, monkeypatch):
    tl = _tl()
    old = load_original("timeline")
    fx = _fx()
    for mod in (tl, old):
        mod._invalidate()
    tl.write("result", "EXPERIMENT koch_vs_sierp ran: koch_dim=1.2699 sierp_dim=1.5637",
             numbers=["koch_dim=1.2699 sierp_dim=1.5637"], name="koch_vs_sierp", dedup="r1")
    tl.write("chat", 'Astra Keeper said: "koch order?" -- I answered: "4^n"', refs={"speaker": "Astra Keeper"},
             dedup="c0")
    # the same chat turn through both versions: identical stored text
    assert tl.note_chat("Wren", fx["request"], fx["response"]) is True
    _join_bg()
    a = [r["payload"]["what"] for r in _rows(temp_ledger) if r["payload"]["kind"] == "chat"][-1]
    u = " ".join(fx["request"].split())
    assert a == f'Wren said: "{old._clip(u, 280)}" -- I answered: "{old._clip(fx["response"], 280)}"'
    assert len(a.split(" -- I answered: ")[0]) <= len("Wren said: \"") + 281
    assert not [r for r in _rows(temp_ledger) if r["payload"]["kind"] == "lesson"]
    for mod in (tl, old):
        mod._invalidate()
    proj = {"title": "Koch curve order and dimension", "claim_id": "C1"}
    assert tl.research_block(proj) == old.research_block(proj)
    for q in ("what did Wren tell you about koch order?", "good morning", "what did you find?"):
        assert tl.chat_block(q) == old.chat_block(q)
        assert tl.chat_block(q, discord=True) == old.chat_block(q, discord=True)
    assert [m["id"] for m in tl.moments(fresh=True)] == [m["id"] for m in old.moments(fresh=True)]
    with pytest.raises(ValueError):
        tl.write("lesson", "x" * 50, dedup="no")
    assert tl.note_lesson("Wren", fx["request"], fx["response"]) is None
    assert tl.lessons_block() == ""


def test_lessons_hidden_again_when_switched_off(temp_ledger, tdir, monkeypatch):
    tl = _tl()
    fx = _fx()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    _ask(tl, tdir, fx)
    assert tl.note_lesson("Wren", fx["request"], fx["response"])
    monkeypatch.delenv("ASTRA_TIMELINE_LESSONS")
    tl._invalidate()
    assert not [m for m in tl.moments(fresh=True) if m["kind"] == "lesson"]
    assert "told me" not in tl.chat_block("what did Wren tell you about koch order?")


# ------------------------------------------------------------------ 1. LESSONS

def test_lesson_from_koch_answer_keeps_key_sentences_and_resolves_the_ask(temp_ledger, tdir, monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO)
    tl = _tl()
    fx = _fx()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    qid = _ask(tl, tdir, fx)
    assert [m["id"][:8] for m in tl.pending_asks(tl.moments(fresh=True))] == [qid]
    assert tl.note_chat("Wren", fx["request"], fx["response"]) is True
    _join_bg()
    tl._invalidate()
    rows = tl.moments(fresh=True)
    les = [m for m in rows if m["kind"] == "lesson"]
    assert len(les) == 1
    L = les[0]
    w = L["what"]
    print("LESSON:", w)
    assert w.startswith("Wren told me: ") and len(w) <= 1200 + 60
    assert "order 5 or 6 is plenty" in w and "4 to the power of the order points" in w
    assert "claim C1" in w and "1.89" in w and "4^n" in w           # my agreement kept too
    assert "paintings" not in w                                       # my unrelated news left out
    assert L["outcome"] == "answered" and L["refs"]["answers"][:8] == qid and L["claim_id"] == "C1"
    assert tl.pending_asks(rows) == []
    res = [m for m in rows if m["kind"] == "ask" and m.get("outcome") == "resolved"]
    assert len(res) == 1 and res[0]["refs"]["target"][:8] == qid and "Wren answered" in res[0]["refs"]["how"]
    assert f"answers q:{qid}" in caplog.text and "marked resolved" in caplog.text
    # the same words again: no second lesson, no second resolve
    assert tl.note_lesson("Wren", fx["request"], fx["response"]) == L["id"]
    assert len([m for m in tl.moments(fresh=True) if m["kind"] == "lesson"]) == 1
    # nothing went to her notes file except the ASK line the test made itself
    assert open(os.path.join(tdir, "notes.txt"), encoding="utf-8").read().count("\n") == 1


def test_correction_without_ask_and_trust_rules(temp_ledger, tdir, monkeypatch):
    tl = _tl()
    fx = _fx()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    mid = tl.note_lesson("Wren", fx["silver_key_request_0011"], fx["silver_key_response_0011"])
    assert mid
    m = [x for x in tl.moments(fresh=True) if x["kind"] == "lesson"][0]
    assert m["outcome"] == "correction" and "silver key" in m["what"] and "your idea, not mine" in m["what"]
    # an old alias of a trusted person counts (people-page main name)
    assert tl.lesson_teacher("Astra Keeper") == "Wren" and tl.lesson_teacher("Jaspie") == "Jasper"
    # a stranger's "correction" is never a lesson
    assert tl.note_lesson("Bob", "Actually, that's not right: koch_curve is capped at order 3 always.", "ok") is None
    # small talk from a trusted person is not a lesson
    assert tl.note_lesson("Wren", "Hi Astra, how are you doing this evening, all well?", "fine") is None
    monkeypatch.setenv("ASTRA_TIMELINE_LESSON_FROM", "Jasper")
    assert tl.note_lesson("Wren", "Actually, that's not right at all: the carpet is 1.89, never 1.5 here.", "ok") is None


def test_lesson_daily_cap(temp_ledger, monkeypatch):
    tl = _tl()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    monkeypatch.setenv("ASTRA_TIMELINE_LESSON_DAILY_CAP", "2")
    got = [tl.note_lesson("Jasper", f"Actually, that's not right: run {i} needs order {i} at most, not 500.", "ok")
           for i in range(3, 6)]
    assert got[0] and got[1] and got[2] is None


# ------------------------------------------------------------------ 2. LESSON_RECALL

def test_lessons_block_bounded_newest_first(temp_ledger, monkeypatch):
    tl = _tl()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    monkeypatch.setenv("ASTRA_TIMELINE_LESSON_RECALL", "1")
    for i in range(6):
        tl.note_lesson("Jasper", f"Actually, that's not right: lesson number {i} says use order {i + 2} " + "x" * 300, "ok")
        time.sleep(0.01)
    tl._invalidate()
    blk = tl.lessons_block(max_chars=1100)
    assert blk.startswith("WHAT I WAS TOLD / LEARNED") and len(blk) <= 1100 + 60
    assert blk.index("lesson number 5") < blk.index("lesson number 4")
    assert "older lessons in my ledger" in blk
    rb = tl.research_block({"title": "helix Betti numbers under noise", "claim_id": "C3"})
    assert "WHAT I WAS TOLD / LEARNED" in rb and rb.count("lesson number 5") == 1
    monkeypatch.setenv("ASTRA_TIMELINE_LESSON_RECALL", "0")
    assert "WHAT I WAS TOLD" not in tl.research_block({"title": "helix Betti numbers under noise", "claim_id": "C3"})


# ------------------------------------------------------------------ 3. CHAT_FULL

def test_chat_full_saves_600_per_side_and_shows_current_name(temp_ledger, monkeypatch):
    tl = _tl()
    fx = _fx()
    monkeypatch.setenv("ASTRA_TIMELINE_CHAT_FULL", "1")
    tl.write("chat", 'Astra Keeper said: "Koch curve order numbers please, how many points at order 12?" '
             '-- I answered: "4^12"', refs={"speaker": "Astra Keeper", "channel": "chat"}, dedup="old")
    assert tl.note_chat("Wren", fx["request"], fx["response"]) is True
    _join_bg()
    tl._invalidate()
    w = [m for m in tl.moments(fresh=True) if m["kind"] == "chat"][-1]["what"]
    told = w.split(" -- I answered: ")[0]
    assert 560 < len(told) <= len('Wren said: "') + 601 and "order 500 could never finish" in told
    blk = tl.chat_block("how many points does the Koch curve have at order 12?")
    assert "Wren said:" in blk and "Astra Keeper said" not in blk
    monkeypatch.setenv("ASTRA_TIMELINE_CHAT_FULL", "0")
    tl._invalidate()
    assert "Astra Keeper said" in tl.chat_block("how many points does the Koch curve have at order 12?")


# ------------------------------------------------------------------ 5. CHAT_LOG

@NEED_ORIG
def test_chat_log_line_only_when_switched_on_and_recall_present(monkeypatch, caplog):
    import logging
    o = open(os.path.join(ORIG, "memory_agent.py"), encoding="utf-8").read()
    s = open(os.path.join(STAGED, "memory_agent.py"), encoding="utf-8").read()
    anchor = "    system = (REPLY_SYSTEM + '\\nThe tool phase has ended."
    assert o.count(anchor) == 1 and s.count(anchor) == 1
    i = s.index("    # ASTRA_TIMELINE_CHAT_LOG")
    added = s[i:s.index(anchor)]
    assert s.replace(added, "", 1) == o                               # nothing else changed
    code = "def f(evidence):\n" + added + "    return 1\n"
    caplog.set_level(logging.INFO)
    ns = {"os": os}
    exec(compile(code, "snippet", "exec"), ns)
    ns["f"]({"my_timeline": "x" * 37})
    assert "chat recall in reply" not in caplog.text
    monkeypatch.setenv("ASTRA_TIMELINE_CHAT_LOG", "1")
    ns["f"]({"other": 1})
    assert "chat recall in reply" not in caplog.text
    ns["f"]({"my_timeline": "x" * 37})
    assert "[TIMELINE] chat recall in reply (37 chars)" in caplog.text


# ------------------------------------------------------------------ 4. PROOF

def test_PROOF_koch_lesson_survives_two_closes_restart_and_new_project(temp_ledger, tdir, monkeypatch):
    """The 23:36 Koch answer, told once in chat: after two project closes and
    a restart (fresh modules, empty caches) her next research prompt for a
    new project carries 'order 5', '4^' and the C1 note -- also after the
    oversized-prompt trim -- and her chat recall returns the lesson."""
    for s in ON:
        monkeypatch.setenv(s, "1")
    tl = _tl()
    fx = _fx()
    qid = _ask(tl, tdir, fx)
    assert tl.note_chat("Wren", fx["request"], fx["response"]) is True     # her real chat path
    _join_bg()
    tl._invalidate()
    lid = [m for m in tl.moments(fresh=True) if m["kind"] == "lesson"][0]["id"]

    for i, title in enumerate(["Simulating Visual Feedback Without Movement (close 1)",
                               "test_koch_dim_n500_safeguard (close 2)"]):
        tl.note_project_start(title, claim_id="C1")
        tl.note_cycle(f"EXPERIMENT: edge_n500_{i}", "ERROR: RUN timed out at 60s. Process killed.",
                      project={"title": title})
        tl.note_project_close(title, "no step progress across 10 cycles", step=1,
                              history=[f"EXPERIMENT: edge_n500_{i} [OUTCOME]: timeout"], claim_id="C1",
                              claims=[], archive="(temp)")
        time.sleep(0.05)

    # restart: fresh modules, nothing cached in memory
    for name in ("timeline", "dream_prompts"):
        sys.modules.pop(name, None)
    import continuity_ledger as cl
    assert str(cl.PATH) == str(temp_ledger)
    tl = importlib.import_module("timeline")
    assert os.path.dirname(os.path.abspath(tl.__file__)) == os.path.abspath(STAGED)
    tl._STATE["affect_source"] = (lambda: {"valence": 0.1})
    assert tl.pending_asks(tl.moments(fresh=True)) == []                   # q resolved, stays resolved

    for project in ({"title": "Box-counting the Menger sponge with noise", "claim_id": "C2", "step": 0},
                    {"title": "Koch curve dimension at higher orders", "claim_id": "C1", "step": 0}):
        block = tl.research_block(project)
        prompt = _architect_prompt(project, block)
        for must in ("order 5", "4^", "claim C1", "WHAT I WAS TOLD / LEARNED", "m:" + lid[:8]):
            assert must in prompt, (must, block)
        assert ("answers my q:" + qid) in prompt
        print(f"--- research block for {project['title']!r}:\n{block}")

    # the same prompt after dream._fit_architect_prompt trims an oversized one (live dream.py)
    import logging
    import token_account
    ns = {"log": logging.getLogger("test.fit")}
    dream_py = os.path.join(STAGED, "dream.py") if os.path.isfile(os.path.join(STAGED, "dream.py")) else os.path.join(LIVE, "dream.py")
    fit = _func_from(dream_py, "_fit_architect_prompt", ns)
    big = prompt.replace("(history)", "old history line\n" * 4000)
    assert token_account.estimate(big) > token_account.WORKING
    trimmed = fit(big, [])
    assert len(trimmed) < len(big)
    for must in ("order 5", "4^", "claim C1"):
        assert must in trimmed, must

    # her chat: the lesson comes back when asked
    chat = tl.chat_block("Do you remember what Wren told you about the Koch curve?")
    assert ("m:" + lid[:8]) in chat and "order 5" in chat and "Wren told me" in chat, chat
    print("--- chat recall:\n" + chat)
