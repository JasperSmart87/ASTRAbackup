"""Wren 1 Dec 2026 (Jasper 20:26): ASTRA_STEP_LOOP_STRICT -- failed COMPUTE is never ok; prose is separated from
her code; every figure in an ANSWER must trace to a successful step's output. Plain python, no live services."""
import os, sys, tempfile
_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_here))
os.environ["ASTRA_STEP_CHAINS"] = os.path.join(tempfile.mkdtemp(), "chains.jsonl")
import step_loop as sl

TB = ('File "C:\\\\Temp\\\\step.py", line 1\n    (my project experiment edge_n2048, run with n_points=64)\n'
      '     ^^^^^^^^^^\nSyntaxError: invalid syntax. Perhaps you forgot a comma?')
SEED = [{"verb": "COMPUTE", "arg": "(my project experiment edge_n2048, run as I wrote it)",
         "result": "n=2048 box_dim=1.5812 drift_from_1.59=0.0088", "ok": True}]
Q = ("My project: my experiment edge_n2048 just ran. What I expected: drift less than 0.05 from ~1.59. "
     "What does its result actually show?")


def scripted(replies):
    it = iter(replies)
    seen = []
    def ask(system, prompt):
        seen.append(prompt)
        return next(it)
    return ask, seen


def setup_function(_f):
    os.environ["ASTRA_STEP_LOOP_STRICT"] = "1"
    os.environ["ASTRA_STEP_CHAINS"] = os.path.join(tempfile.mkdtemp(), "chains.jsonl")


def test_failure_detection():
    assert sl.compute_failed(TB) == "a traceback"
    assert sl.compute_failed("Traceback (most recent call last):\n  x\nZeroDivisionError: division by zero")
    assert sl.compute_failed("=== RUN s → FAILED (rc=1, 0.2s, s.py) ===\nSTDOUT:\npartial 12\n")
    assert sl.compute_failed("STDOUT:\n12\nprocess exited with code 2")
    assert sl.compute_failed("ERROR: the step could not run")
    assert sl.compute_failed("ValueError: bad shape")
    ok_run = "=== RUN s → SUCCESS (rc=0, 0.2s, s.py) ===\nSTDERR:\ns.py:3: RuntimeWarning: overflow\nSTDOUT:\nmean_error=0.02\n"
    assert sl.compute_failed(ok_run) == ""
    assert sl.compute_failed("STDOUT:\nerror rate 0.12 at n=512\n") == ""


def test_failed_compute_is_never_ok_even_with_partial_stdout():
    ask, seen = scripted(["DO: COMPUTE:\nprint(12)\n1/0", "DO: ANSWER: no result yet", "DO: ANSWER: still none"])
    raw = "=== RUN s → FAILED (rc=1, 0.1s, s.py) ===\nSTDERR:\nTraceback (most recent call last):\nZeroDivisionError: division by zero\nSTDOUT:\n12\n"
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", do_compute=lambda c, k: raw)
    st = rec["steps"][0]
    assert not st["ok"] and st["result"].startswith("ERROR: the computation failed (a traceback)")
    assert "ZeroDivisionError" in st["result"]                     # the error itself is shown so she can fix it
    assert "That COMPUTE failed" in seen[1]


def test_prose_before_indented_code_is_separated_and_code_unchanged():
    arg = ("(my project experiment edge_n2048, run with n_points=512)\n"
           "   from astra_tools.fractals import sierpinski\n   for n in (512,):\n       print(n)")
    code, said = sl.code_from(arg)
    assert code == "from astra_tools.fractals import sierpinski\nfor n in (512,):\n    print(n)"
    assert said == "(my project experiment edge_n2048, run with n_points=512)"
    code, said = sl.code_from("print(1)\nx = 2\nThat should show the drift.")
    assert code == "print(1)\nx = 2" and said == "That should show the drift."
    code, said = sl.code_from("import math\n  print(math.pi)")        # begun on the COMPUTE: line
    assert code == "import math\nprint(math.pi)" and said == ""
    assert sl.code_from("x = 1\nprint(x)") == ("x = 1\nprint(x)", "")


def test_separation_is_fed_back():
    ran = []
    ask, seen = scripted(["DO: COMPUTE: (my run at n_points=512)\n   print('box_dim 1.5790')",
                          "DO: ANSWER: box_dim 1.5790", "KEEP"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "",
                 do_compute=lambda c, k: (ran.append(c) or "STDOUT:\nbox_dim 1.5790\n"))
    assert ran == ["print('box_dim 1.5790')"]
    assert "moved to WHY and only the code ran" in seen[1]
    assert rec["grounded"]


def test_f9cf2e91fcf2_partly_grounded_answer_is_unsupported_then_digs():
    """The 20:25 dry run: failed steps, then an answer quoting real seed numbers plus an n=64 drift '~0.03' that no
    step produced; REVIEW said KEEP. Now REVIEW cannot keep it: unsupported, and she digs."""
    ran = []
    ask, seen = scripted([
        "DO: COMPUTE:\n(my project experiment edge_n2048, run with n_points=64)\nprint(drift_at_64)",
        "DO: ANSWER: for n_points=2048 the dimension was 1.5812 (drift 0.0088), within ±0.05; at n_points=64 the drift was ~0.03.",
        "WHY: I need the n=64 run for real\nDO: COMPUTE:\nprint('n=64 box_dim=1.5512 drift_from_1.59=0.0388')",
        "DO: ANSWER: at n=2048 drift 0.0088 (1.5812); at n=64 drift 0.0388 (1.5512), both under 0.05.",
        "KEEP",
    ])
    outs = iter([TB, "STDOUT:\nn=64 box_dim=1.5512 drift_from_1.59=0.0388\n"])
    rec = sl.run(Q, "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", seed=SEED,
                 do_compute=lambda c, k: (ran.append(c) or next(outs)))
    assert not rec["steps"][1]["ok"]                                    # the traceback step failed
    auto = [t for t in rec["turns"] if t.get("auto")]
    assert auto and auto[0]["review"] == "unsupported" and auto[0]["untraced"] == ["64", "0.03"]
    assert "UNSUPPORTED" in seen[2] and "64, 0.03 are not in the output" in seen[2]
    assert len(seen) == 5 and "REVIEW before it counts" in seen[4]    # her own REVIEW only for the traced answer
    assert rec["grounded"] and rec["end"] == "answered" and "0.0388" in rec["answer"]
    rows = sl.chain_rows([rec])
    assert all(r["completion"] for r in rows) and not any("~0.03" in r["completion"] for r in rows)


def test_numbers_in_a_failed_step_ground_nothing():
    ask, _ = scripted(["DO: COMPUTE:\nx = n_points_64", "DO: ANSWER: n_points was 64 and line 17 failed",
                       "DO: ANSWER: it was 64"])
    tb = 'Traceback (most recent call last):\n  File "s.py", line 17, in <module>\nNameError: n_points_64 = 64'
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", do_compute=lambda c, k: tb)
    assert not rec["grounded"]


def test_rounded_figures_and_question_figures_trace():
    steps = [dict(SEED[0])]
    assert sl.untraced_figures("dimension about 1.58, drift 0.009, under the 0.05 I set", steps, Q) == []
    assert sl.untraced_figures("drift 0.0088 and 2.7 elsewhere", steps, Q) == ["2.7"]
    assert sl.untraced_figures("38.71% of minutes", [{"result": "ratio 0.3871", "ok": True}], "") == []
    assert sl.untraced_figures("3 runs, step 4", steps, "") == []          # single digits are not findings
    ok, why, loose = sl.check_answer("drift 0.0088 and 0.03 at n=64", steps + [
        {"verb": "COMPUTE", "arg": "n_points=64", "result": "ERROR: the computation failed ... n_points=64 0.03", "ok": False}], Q)
    assert ok and loose == ["0.03", "64"]


def test_corrected_rerun_after_failure_is_allowed_identical_is_not():
    ran = []
    code = "rs = load_records()\nvals = [r['minutes'] for r in rs]\nprint(len(vals), sum(vals))"
    ask, seen = scripted(["DO: COMPUTE:\n" + code, "DO: COMPUTE:\n" + code.replace("minutes", "minute"),
                          "DO: COMPUTE:\n" + code.replace("minutes", "minute"), "DO: ANSWER: 31 rows", "KEEP"])
    outs = iter(["Traceback (most recent call last):\nKeyError: 'minutes'", "STDOUT:\n31 412\n"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", steps_max=4,
                 do_compute=lambda c, k: (ran.append(c) or next(outs)))
    assert len(ran) == 2                                    # the corrected near-copy ran; the identical one did not
    assert rec["steps"][1]["ok"] and "already taken" in seen[3]


def test_last_turn_partial_answer_does_not_count():
    ask, _ = scripted(["DO: COMPUTE:\nprint(11)", "DO: COMPUTE:\nprint(22)", "DO: ANSWER: 22 rows, and 57 last week"])
    rec = sl.run("q", "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", steps_max=2,
                 do_compute=lambda c, k: "STDOUT:\n" + c[6:8] + "\n")
    assert not rec["grounded"] and rec["end"] == "unsupported_at_end"


def test_project_seed_traceback_is_not_ok():
    os.environ["ASTRA_STEP_LOOP"] = "1"; os.environ["ASTRA_STEP_LOOP_PROJECT"] = "1"
    class Art:
        def web_search(self, q, limit=3): return ""
        def read_document(self, f): return ""
    class Brain:
        artificer = Art()
        replies = iter(["DO: ANSWER: it could not be settled: the run failed", "DO: ANSWER: it cannot be settled"])
        def query_lm(self, prompt, system=None, temp=0.7): return next(self.replies)
    class Sub:
        brain = Brain()
        def _is_offline(self, s): return False
        def _assistant_leak(self, s): return False
        def _conversation_yield(self): return False
        def _execute_command_chain(self, c): return ""
        def _curio_fix_once(self, n, c, raw): return raw
    rec = sl.run_project(Sub(), {"title": "Fractals"}, "EXPERIMENT: e1 | print(1)", TB, "thought")
    assert rec["steps"][0]["seed"] and not rec["steps"][0]["ok"]
    assert rec["steps"][0]["result"].startswith("ERROR: the computation failed")


def test_switch_off_is_as_before():
    os.environ["ASTRA_STEP_LOOP_STRICT"] = "0"
    try:
        assert sl.compute_result(TB) == sl.compute_view(TB)
        ok, _, loose = sl.check_answer("drift 0.0088 and 0.03", [dict(SEED[0])], Q)
        assert ok and loose == []
    finally:
        os.environ["ASTRA_STEP_LOOP_STRICT"] = "1"


def test_label_without_code_is_not_run():
    ran = []
    ask, seen = scripted(["DO: COMPUTE: (my project experiment edge_n2048, run with n_points=512)",
                          "DO: ANSWER: 1.5812 at 2048", "KEEP"])
    rec = sl.run(Q, "", ask=ask, do_search=lambda q: "", do_read=lambda a: "", seed=SEED,
                 do_compute=lambda c, k: (ran.append(c) or ""))
    assert ran == [] and "sentence, not python" in seen[1]
    assert sl.no_python("(my run, n_points=512)") and not sl.no_python("x = (1,\nprint(x)")


def test_whole_multiline_answer_is_checked():
    st = sl.parse_step("WHY: w\nDO: ANSWER: across seeds:\n- seed 42: 1.6221\n- seed 123: 1.5725\nWHY: extra")
    assert st["arg"] == "across seeds:\n- seed 42: 1.6221\n- seed 123: 1.5725"
    steps = [{"verb": "COMPUTE", "arg": "x", "result": "[(42, 1.6220648), (123, 1.5724817)]", "ok": True}]
    assert sl.untraced_figures(st["arg"], steps, "") == []
    assert sl.untraced_figures(st["arg"] + "\n- seed 789: 1.9", steps, "") == ["789", "1.9"]
