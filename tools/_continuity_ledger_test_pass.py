"""Reconcile test_continuity_ledger with two deliberate policy changes.

- 2026-07-31 no-phantom-RECORD: an experiment with no recordable
  measurement must not latch record_experiment (it walled EXPERIMENT
  forever, live). Seeds gain a real STDOUT number.
- B4 starvation: an empty SI queue elevates mode=self_improve by
  design; the ledger test isolates it like the lifecycle suite does.
"""
import io
import py_compile

p = "Test/test_continuity_ledger.py"
s = io.open(p, encoding="utf-8-sig").read()
NL = chr(92) + "n"

old = "from continuity import ContinuityLedger, derive_obligation, format_obligation_for_prompt\n"
assert s.count(old) == 1
s = s.replace(old, old + "import continuity as continuity_module\n")

# recordable measurements (2026-07-31: no claim/number -> no RECORD latch)
pairs = [
    ('        "SUCCESS: EXPERIMENT \'exp_demo\' ran.' + NL + '[OUTCOME]: EXPERIMENT_RAN",',
     '        "SUCCESS: EXPERIMENT \'exp_demo\' ran.' + NL + 'STDOUT: t=0.42' + NL + '[OUTCOME]: EXPERIMENT_RAN",'),
    ('        "SUCCESS: EXPERIMENT \'exp_signal\' ran (saved as paper/experiments/exp_signal.py). "\n'
     '        "RESULT_REF: paper/figures/exp_signal_result.json.' + NL + '"\n'
     '        "[OUTCOME]: EXPERIMENT_RAN"',
     '        "SUCCESS: EXPERIMENT \'exp_signal\' ran (saved as paper/experiments/exp_signal.py). "\n'
     '        # a recordable number is required since the 2026-07-31\n'
     '        # no-phantom-RECORD fix\n'
     '        "STDOUT: signal_mean=0.83' + NL + '"\n'
     '        "RESULT_REF: paper/figures/exp_signal_result.json.' + NL + '"\n'
     '        "[OUTCOME]: EXPERIMENT_RAN"'),
    ('        "SUCCESS: EXPERIMENT \'exp_c1_signal\' ran (saved as paper/experiments/exp_c1_signal.py). "\n'
     '        "RESULT_REF: paper/figures/exp_c1_signal_result.json.' + NL + '"\n'
     '        "[OUTCOME]: EXPERIMENT_RAN"',
     '        "SUCCESS: EXPERIMENT \'exp_c1_signal\' ran (saved as paper/experiments/exp_c1_signal.py). "\n'
     '        "STDOUT: signal=1.7' + NL + '"\n'
     '        "RESULT_REF: paper/figures/exp_c1_signal_result.json.' + NL + '"\n'
     '        "[OUTCOME]: EXPERIMENT_RAN"'),
    ('        "SUCCESS: EXPERIMENT \'exp_c7_signal\' ran.' + NL + '[OUTCOME]: EXPERIMENT_RAN"',
     '        "SUCCESS: EXPERIMENT \'exp_c7_signal\' ran.' + NL + 'STDOUT: signal=2.4' + NL + '[OUTCOME]: EXPERIMENT_RAN"'),
    ('            "SUCCESS: EXPERIMENT \'exp_signal\' ran.' + NL + '[OUTCOME]: EXPERIMENT_RAN"',
     '            "SUCCESS: EXPERIMENT \'exp_signal\' ran.' + NL + 'STDOUT: signal_mean=0.83' + NL + '[OUTCOME]: EXPERIMENT_RAN"'),
]
for old, new in pairs:
    assert s.count(old) == 1, f"anchor not unique: {old[:70]!r}"
    s = s.replace(old, new)

# the ledger test isolates B4 starvation (deliberate policy, not noise)
old = "def test_ledger_records_bounded_events_and_active_obligation(tmp_path):\n"
assert s.count(old) == 1
s = s.replace(
    old,
    "def test_ledger_records_bounded_events_and_active_obligation(tmp_path, monkeypatch):\n"
    "    # B4: an empty SI queue elevates mode=self_improve by design;\n"
    "    # this test is about the ledger's bounds and derived obligation.\n"
    '    monkeypatch.setattr(continuity_module, "_si_queue_starvation",\n'
    "                        lambda workspace=\"\": None)\n")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("continuity_ledger reconciled")
