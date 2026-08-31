"""Reconcile the last three lifecycle tests to the current contracts.

- research gate (research_request.py, 2026-08-10): the test predates it
  and exercises the RESEARCH outcome path, so model the CONFIG knob off.
- whole-chain preflight: an invalid later step means NO step executes;
  the old register-then-halt assertions describe removed semantics.
- no-phantom-RECORD (2026-07-31): an experiment with no claim and no
  recordable number must not latch RECORD, so the seed row gains a real
  measurement; the render wording assertions follow the current text.
"""
import io
import py_compile

p = "Test/test_dream_cycle_lifecycle.py"
s = io.open(p, encoding="utf-8-sig").read()

old = "import continuity as continuity_module\n"
assert s.count(old) == 1
s = s.replace(old, old + "import research_request as research_request_module\n")

old = ('def test_research_action_advances_project_and_records_literature_outcome(tmp_path, monkeypatch):\n'
       '    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)\n')
assert s.count(old) == 1
s = s.replace(old, old
              + '    # Research is request-gated now (research_request.py,\n'
              '    # 2026-08-10); this test predates the gate and exercises the\n'
              '    # RESEARCH outcome path itself, so model the knob being off.\n'
              '    monkeypatch.setattr(research_request_module, "gated",\n'
              '                        lambda: False)\n')

old = ('    assert "SUCCESS: registered hypothesis" in result\n'
       '    assert "invalid Python before write" in result\n'
       '    assert "[CHAIN HALTED at step 2]" in result\n'
       '    assert brain.state.project["step"] == 1\n'
       '    assert any("[OUTCOME]: COMMAND_FAILED" in item for item in brain.state.project["history"])\n')
assert s.count(old) == 1
s = s.replace(old,
              '    # Chains preflight as a WHOLE now: an invalid later step means\n'
              '    # no step executes -- stronger than the old register-then-halt\n'
              '    # contract (the bad chain registers nothing at all).\n'
              '    assert "ABORTED BY PREFLIGHT" in result\n'
              '    assert "My EXPERIMENT has 1 problem" in result\n'
              '    assert "Step 2" in result\n'
              '    assert brain.state.project["step"] == 1\n'
              '    assert any("[OUTCOME]: PREFLIGHT_ABORTED" in item for item in brain.state.project["history"])\n')

NL = chr(92) + "n"  # the two characters backslash-n, heredoc-proof
old = ('        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_signal -> "\n'
       '        "SUCCESS: EXPERIMENT \'exp_signal\' ran (saved as paper/experiments/exp_signal.py). "\n'
       '        "RESULT_REF: paper/figures/exp_signal_result.json.' + NL + '"\n'
       '        "[OUTCOME]: EXPERIMENT_RAN",\n')
assert s.count(old) == 1
s = s.replace(old,
              '        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_signal -> "\n'
              '        "SUCCESS: EXPERIMENT \'exp_signal\' ran (saved as paper/experiments/exp_signal.py). "\n'
              '        # A recordable measurement is required since 2026-07-31: no\n'
              '        # claim AND no number must not latch RECORD (it walled\n'
              '        # EXPERIMENT forever, live).\n'
              '        "STDOUT: signal_mean=0.83' + NL + '"\n'
              '        "RESULT_REF: paper/figures/exp_signal_result.json.' + NL + '"\n'
              '        "[OUTCOME]: EXPERIMENT_RAN",\n')

old = ('    assert "ACTIVE OBLIGATION: RECORD EXPERIMENT RESULT" in brain.prompts[0]\n'
       '    assert "Required next move: HYPOTHESIZE:" in brain.prompts[0]\n'
       '    assert "latest result from experiment exp_signal" in brain.prompts[0]\n')
assert s.count(old) == 1
s = s.replace(old,
              '    assert "ACTIVE OBLIGATION: RECORD EXPERIMENT RESULT" in brain.prompts[0]\n'
              '    assert "Required next move: HYPOTHESIZE:" in brain.prompts[0]\n'
              '    # the obligation now carries the experiment and its actual number\n'
              '    assert "Experiment: exp_signal" in brain.prompts[0]\n'
              '    assert "signal_mean=0.83" in brain.prompts[0]\n')

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("three tests reconciled to the current contracts")
