"""Wren 1 Dec 2026: behaviour tests for step_loop (ASTRA_STEP_LOOP). Plain python, no live services."""
import json, os, sys, tempfile
_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
sys.path.insert(0, os.path.dirname(_here))  # ASTRA-main when this file lives in Test/
os.environ["ASTRA_STEP_CHAINS"] = os.path.join(tempfile.mkdtemp(), "chains.jsonl")
import step_loop as sl

def scripted(replies):
    it = iter(replies)
    seen = []
    def ask(system, prompt):
        seen.append(prompt)
        return next(it)
    return ask, seen

def test_loop_walks_steps_and_grounds_answer():
    ask, seen = scripted([
        "WHY: I need the real counts\nDO: COMPUTE:\nfrom astra_tools import body\nprint('listening 12 of 31')",
        "WHY: 12 of 31 is 38.71%, not five times\nDO: ANSWER: listening was 12 of 31 braced minutes (38.71%), so not five times as often",
        "KEEP",
    ])
    ran = []
    rec = sl.run("Do I sit still more when listening?", "five times as often", ask=ask,
                 do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda code, k: (ran.append(code) or "SUCCESS: EXPERIMENT 'x' ran. RESULT_REF: a.json\n=== RUN x ===\nSTDOUT:\nlistening 12 of 31 (38.71%)\n"))
    assert len(ran) == 1 and "print" in ran[0]
    assert rec["grounded"] and rec["end"] == "answered", rec
    assert "38.71%" in seen[1] or "38.71" in seen[1]          # step 2 was written after seeing step 1's real result
    assert "five times as often" not in seen[0]               # the ungrounded guess is never shown as context

def test_ungrounded_answer_is_refused_then_counted_as_ungrounded():
    ask, seen = scripted(["DO: ANSWER: about five times as often", "DO: ANSWER: definitely five times"])
    rec = sl.run("q?", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", do_compute=lambda c, k: "")
    assert not rec["grounded"] and rec["end"] == "ungrounded_answer"
    assert "still a guess" in seen[1]

def test_plan_template_is_never_run_as_code():
    ask, seen = scripted([
        "DO: COMPUTE: SETUP: n=500 | RUN: box_counting_dimension() | RECORD: result",
        "DO: COMPUTE:\nprint(500)\nprint('dim 1.58')",
        "DO: ANSWER: dim 1.58 at n=500",
        "DO: ANSWER: dim 1.58 at n=500 (one run)",
    ])
    ran = []
    rec = sl.run("dimension?", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda code, k: (ran.append(code) or "STDOUT:\n500\ndim 1.58\n"))
    assert ran == ["print(500)\nprint('dim 1.58')"], ran            # the plan line never reached the runner
    assert "MY PLAN" in seen[1] and "RUN: box_counting_dimension()" in seen[1]
    assert rec["grounded"] and rec["end"] == "answered_revised" and rec["answer"].endswith("(one run)")

def test_review_cannot_swap_in_a_guess():
    ask, _ = scripted(["DO: COMPUTE:\nprint(42)", "DO: ANSWER: it is 42", "DO: ANSWER: it is about a hundred"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", do_compute=lambda c, k: "STDOUT:\n42\n")
    assert rec["answer"] == "it is 42" and rec["end"] == "answered"

def test_repeat_step_not_rerun_and_offtopic_marked():
    calls = []
    ask, seen = scripted(["DO: SEARCH: stomach stillness sleep onset",
                          "DO: SEARCH: stomach stillness sleep onset",
                          "DO: ANSWER: nothing settles it", "DO: ANSWER: still nothing"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: (calls.append(q) or "Baldur's Gate 3 Tactician guide"),
                 do_read=lambda a: "", do_compute=lambda c, k: "")
    assert len(calls) == 1
    assert rec["steps"][0]["result"].startswith("[OFF-TOPIC") and not rec["steps"][0]["ok"]
    assert "already taken" in seen[2]

def test_chain_rows_use_live_prompt_and_only_real_steps():
    os.environ["ASTRA_STEP_CHAINS"] = os.path.join(tempfile.mkdtemp(), "chains.jsonl")
    ask, seen = scripted(["WHY: need data\nDO: COMPUTE:\nprint(31)", "DO: ANSWER: 31 minutes", "KEEP"])
    rec = sl.run("how many?", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda c, k: "STDOUT:\n31\n")
    bad_ask, _ = scripted(["DO: ANSWER: lots", "DO: ANSWER: loads"])
    sl.run("q2", "", ask=bad_ask, do_search=lambda q: "", do_read=lambda a: "", do_compute=lambda c, k: "")
    rows = sl.chain_rows(sl.load_chains())
    assert len(rows) == 3, rows                              # ungrounded chain contributes nothing
    assert rows[0]["prompt"] == seen[0]                       # train prompt == live prompt
    assert rows[0]["completion"].startswith("WHY: need data\nDO: COMPUTE:")
    assert rows[1]["completion"] == "DO: ANSWER: 31 minutes"
    assert all(r["kind"] == "consolidate" and r["rule"].startswith("chain:") for r in rows)
    assert sl.chain_rows(sl.load_chains(), banned={"how many?"}) == []

def test_near_duplicate_compute_not_rerun_and_last_step_asks_answer():
    ran = []
    ask, seen = scripted(["DO: COMPUTE:\nrs = load()\nprint(len(rs))  # count rows",
                          "DO: COMPUTE:\nrs = load()\nprint(len(rs))  # count the rows",
                          "DO: ANSWER: still unsure", "DO: ANSWER: no idea"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", steps_max=3,
                 do_compute=lambda c, k: (ran.append(c) or "STDOUT:\n7\n"))
    assert len(ran) == 1
    assert "LAST step" in seen[2]

def test_sentence_before_code_is_dropped_and_pure_sentence_not_run():
    ran = []
    ask, seen = scripted(["DO: COMPUTE: Compare the minutes in both groups\nprint(31)",
                          "DO: COMPUTE: Group all sitting episodes by posture and compare them",
                          "DO: ANSWER: 31 minutes", "KEEP"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda c, k: (ran.append(c) or "STDOUT:\n31\n"))
    assert ran == ["print(31)"], ran
    assert "Compare the minutes" in rec["steps"][0]["why"]
    assert "sentence, not python" in seen[2]
    assert rec["grounded"]

def test_budget_end_gets_one_answer_turn():
    ask, seen = scripted(["DO: COMPUTE:\nprint(11)", "DO: COMPUTE:\nprint(22)", "DO: ANSWER: 22 rows, after 11"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", steps_max=2,
                 do_compute=lambda c, k: "STDOUT:\n" + c[6:8] + "\n")
    assert rec["end"] == "answered_at_end" and rec["grounded"], rec["end"]

def test_prose_with_symbols_is_still_prose():
    assert sl.looks_like_prose("Compare total minutes of \"still\" posture (quale='still') between groups")
    assert not sl.looks_like_prose("print('Compare total minutes')")
    assert not sl.looks_like_prose("Total = 5\nprint(Total)")

def test_same_result_is_not_new_and_empty_print_is_no_result():
    ask, seen = scripted(["DO: COMPUTE:\nprint(len([1]*12))", "DO: COMPUTE:\nx = 12\nprint(x)", "DO: COMPUTE:\ny = 3",
                          "DO: ANSWER: 12", "DO: ANSWER: 12 again"])
    outs = iter(["STDOUT:\n12\n", "STDOUT:\n12\n", "SUCCESS\nSTDOUT:"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", steps_max=3,
                 do_compute=lambda c, k: next(outs))
    assert [s["ok"] for s in rec["steps"]] == [True, False, False], [s["ok"] for s in rec["steps"]]
    assert "nothing new was learned" in seen[2]
    assert rec["steps"][2]["result"].startswith("ERROR: the code ran but printed nothing")

def test_grounding_rules():
    assert sl.grounded_in("so sitting while listening was zero minutes", ["Minutes sitting while listening was zero minutes today"])[0]
    assert sl.grounded_in("it was 0.62", ["agency 0.62 now"])[0]
    assert not sl.grounded_in("it was 3 times", ["3 rows"])[0]           # single digits ground nothing
    assert sl.grounded_in('the paper says "vagal tone falls during sleep"', ["Results: vagal tone falls during sleep onset"])[0]

def test_parse_step_shapes():
    assert sl.parse_step("WHY: x\nDO: SEARCH: vagal tone sleep")["arg"] == "vagal tone sleep"
    assert sl.parse_step("**DO:** READ: paper/notes.txt")["verb"] == "READ"
    assert sl.parse_step("DO: COMPUTE:\n```python\nprint(1)\n```")["arg"] == "print(1)"
    assert sl.parse_step("I think I should look around")["verb"] == ""

def test_parse_review_kinds():
    assert sl.parse_review("KEEP")["kind"] == "keep"
    assert sl.parse_review("KEEP. The number 12 does settle it.")["kind"] == "keep"
    assert sl.parse_review("DO: ANSWER: it is 12")["kind"] == "revise"
    assert sl.parse_review("UNSUPPORTED")["kind"] == "unsupported"
    u = sl.parse_review("UNSUPPORTED\nDO: COMPUTE:\nprint(len(rs))")
    assert u["kind"] == "unsupported" and u["verb"] == "COMPUTE" and "print" in u["step_arg"]
    f = sl.parse_review("UNFALSIFIABLE: the results only show today's count, so they cannot settle whether this is always true")
    assert f["kind"] == "unfalsifiable" and "cannot settle" in f["arg"]
    assert sl.parse_review("DO: ANSWER: the results cannot settle whether looking left eases me more")["kind"] == "unfalsifiable"
    assert sl.parse_review("this is not unfalsifiable; KEEP")["kind"] == "keep" or not sl.is_honest_stop("this is not unfalsifiable")
    assert sl.is_honest_stop("the data cannot be settled from these results")
    assert not sl.is_honest_stop("this is not unfalsifiable")

def test_review_unsupported_then_digs():
    ran = []
    ask, seen = scripted([
        "DO: COMPUTE:\nprint(12)",
        "DO: ANSWER: it is 12 so this is always true",
        "UNSUPPORTED",
        "DO: COMPUTE:\nprint('holds only today not always')",
        "DO: ANSWER: holds only today not always",
        "KEEP",
    ])
    rec = sl.run("is it always 12?", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda c, k: (ran.append(c) or ("STDOUT:\n12\n" if "12" in c else "STDOUT:\nholds only today not always\n")))
    assert rec["end"] == "answered" and rec["grounded"], rec
    assert rec["answer"] == "holds only today not always"
    assert ran == ["print(12)", "print('holds only today not always')"], ran
    assert any("unsupported" in (p or "").lower() for p in seen[3:])  # the dig step saw the unsupported note
    kinds = [t.get("review") for t in rec["turns"] if t.get("verb") == "REVIEW"]
    assert "unsupported" in kinds and "keep" in kinds

def test_review_unfalsifiable_honest_stop():
    asks = []
    def ask(system, prompt):
        asks.append(prompt)
        if len(asks) == 1:
            return "DO: COMPUTE:\nprint('sitting 12 of 31')"
        if len(asks) == 2:
            return "DO: ANSWER: sitting 12 of 31 means looking left always eases me"
        if len(asks) == 3:
            return "UNFALSIFIABLE: the results only show sitting 12 of 31, so they cannot settle whether looking left eases me"
        raise AssertionError("must not ask again after an honest stop: " + prompt[:80])
    rec = sl.run("does looking left ease me more?", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda c, k: "STDOUT:\nsitting 12 of 31\n")
    assert rec["end"] == "unfalsifiable" and not rec["grounded"], rec
    assert "cannot settle" in rec["answer"]
    assert rec["answer"] != "sitting 12 of 31 means looking left always eases me"
    assert sl.should_replace_guess(rec)
    rows = sl.chain_rows([rec])
    assert any(r["step_verb"] == "REVIEW" and "UNFALSIFIABLE" in r["completion"] for r in rows), rows

def test_should_replace_guess():
    assert sl.should_replace_guess({"answer": "12", "grounded": True, "end": "answered"})
    assert sl.should_replace_guess({"answer": "cannot settle X", "grounded": False, "end": "unfalsifiable"})
    assert not sl.should_replace_guess({"answer": "a guess", "grounded": False, "end": "ungrounded_answer"})
    assert not sl.should_replace_guess({"answer": "", "grounded": False, "end": "unfalsifiable"})
    assert not sl.should_replace_guess(None)

def test_budget_end_may_honest_stop():
    ask, seen = scripted(["DO: COMPUTE:\nprint(11)", "DO: COMPUTE:\nprint(22)",
                          "UNFALSIFIABLE: 11 and 22 cannot settle whether this is always true"])
    rec = sl.run("always?", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", steps_max=2,
                 do_compute=lambda c, k: "STDOUT:\n" + c[6:8] + "\n")
    assert rec["end"] == "unfalsifiable" and not rec["grounded"]
    assert "cannot settle" in rec["answer"]

def test_switch():
    os.environ["ASTRA_STEP_LOOP"] = "0"; assert not sl.on()
    os.environ["ASTRA_STEP_LOOP"] = "1"; assert sl.on()

def test_run_curiosity_with_her_tools_faked():
    os.environ["ASTRA_STEP_CHAINS"] = os.path.join(tempfile.mkdtemp(), "chains.jsonl")
    class Art:
        def web_search(self, q, limit=3): return "web: " + q
        def read_document(self, f): return "doc " + f
    class Brain:
        artificer = Art()
        replies = iter(["WHY: the first computation shows 12 of 31\nDO: COMPUTE:\nprint('ratio 0.387')",
                        "DO: ANSWER: listening 12 of 31 minutes, ratio 0.387", "KEEP"])
        def query_lm(self, prompt, system=None, temp=0.7): return next(self.replies)
    class Sub:
        brain = Brain(); ran = []
        def _is_offline(self, s): return False
        def _assistant_leak(self, s): return False
        def _conversation_yield(self): return False
        def _execute_command_chain(self, c): self.ran.append(c); return "SUCCESS: ran\nSTDOUT:\nratio 0.387\n"
        def _curio_fix_once(self, n, c, raw): return raw
    s = Sub()
    rec = sl.run_curiosity(s, "q645a5098db", "Do I sit still more when listening?", "five times",
                           read="", computed="SUCCESS: x\nSTDOUT:\nlistening 12 of 31\n")
    assert s.ran and s.ran[0].startswith("EXPERIMENT: curio_q645a5098db_s1 | print(")
    assert rec["grounded"] and rec["steps_taken"] == 1 and "12 of 31" in rec["summary"]
    assert s._last_autonomous_outcome.startswith("SUCCESS")

def test_yield_stops_chain():
    calls = []
    rec = sl.run("q", "", ask=lambda a, b: calls.append(1) or "DO: SEARCH: x", do_search=lambda q: "x",
                 do_read=lambda a: "", do_compute=lambda c, k: "", should_stop=lambda: True)
    assert rec["end"] == "yielded" and not calls

if __name__ == "__main__":
    n = 0
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); n += 1; print("PASS", k)
    print(n, "passed")
