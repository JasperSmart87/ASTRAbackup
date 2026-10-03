"""The "attempt 1/2" she was told about never had a 2.

Measured 2026-09-03 over her last 120 curiosity artifacts: 60 failed at
attempt 1 and not one has a second attempt, while the runner's message says
"(attempt 1/2). Fix the single error or simplify it". The runner counts
failures per experiment NAME and expects the caller to re-issue a fixed
one; the Architect's loop does, the curiosity loop never did.

Now a failure is handed back with the error, she fixes it ONCE, and it runs
again under the same name. Never unchanged; SKIP is no fix; a refusal or a
downgrade is not hers to fix; the switch is CONFIG.project.curiosity_fix_attempts.
"""
from __future__ import annotations

import io
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
dream = pytest.importorskip("dream")
S = dream.Subconscious

CODE = "import json\nrows = json.load(open('x.json'))\nprint(rows['n'])\n"
FIXED = "import json\nrows = json.load(open('x.json'))\nprint(len(rows))\n"
ERROR = ("ERROR: EXPERIMENT 'curio_q1' failed (attempt 1/2). Fix the single error or "
         "simplify it; do not re-run unchanged.\nRUN OUTPUT:\n=== RUN x.py -> FAILED (rc=1) ===\n"
         "STDERR:\nTraceback (most recent call last):\n  File \"x.py\", line 3, in <module>\n"
         "    print(rows['n'])\nTypeError: list indices must be integers or slices, not str\n"
         "RESULT_REF: paper/artifacts/curio_q1.json")


def _stub(answer, second="SUCCESS: EXPERIMENT 'curio_q1' ran. RESULT_REF: a.json\n3"):
    calls = {"asked": [], "ran": []}

    def query_lm(prompt, system="", temp=0.0, **kw):
        calls["asked"].append((prompt, system))
        return answer

    def run(cmd):
        calls["ran"].append(cmd)
        return second

    stub = SimpleNamespace(brain=SimpleNamespace(query_lm=query_lm),
                           _execute_command_chain=run,
                           _is_offline=lambda s: False,
                           _unfence=S._unfence,
                           _curio_fix_tries=S._curio_fix_tries)
    return stub, calls


def test_a_failure_is_fixed_once_and_run_again_under_the_same_name():
    stub, calls = _stub("```python\n" + FIXED + "```")
    out = S._curio_fix_once(stub, "curio_q1", CODE, ERROR)
    assert out.startswith("SUCCESS"), "the second run's result is what she carries on with"
    assert calls["ran"] == ["EXPERIMENT: curio_q1 | " + FIXED.strip()]
    prompt, system = calls["asked"][0]
    assert "TypeError: list indices must be integers or slices, not str" in prompt.split("The full report")[0], (
        "the error, last line first, before the report")
    assert CODE.strip() in prompt and "SKIP" in prompt


def test_a_second_failure_is_carried_as_it_is():
    stub, calls = _stub(FIXED, second="EXPERIMENT DOWNGRADED: 'curio_q1' failed 2x and was recorded as a Limitation.")
    out = S._curio_fix_once(stub, "curio_q1", CODE, ERROR)
    assert out.startswith("EXPERIMENT DOWNGRADED") and len(calls["ran"]) == 1, "one fix, no more"


def test_unchanged_code_is_never_re_run():
    stub, calls = _stub("```python\n" + CODE.replace("\n", "\n\n") + "\n```")   # same code, other whitespace
    assert S._curio_fix_once(stub, "curio_q1", CODE, ERROR) == ERROR
    assert calls["ran"] == []


def test_skip_and_a_fix_without_a_print_are_no_fix():
    stub, calls = _stub("SKIP")
    assert S._curio_fix_once(stub, "curio_q1", CODE, ERROR) == ERROR and calls["ran"] == []
    stub, calls = _stub("import json\nrows = json.load(open('x.json'))\n")
    assert S._curio_fix_once(stub, "curio_q1", CODE, ERROR) == ERROR and calls["ran"] == []


def test_a_success_a_refusal_and_a_downgrade_are_not_hers_to_fix():
    for raw in ("SUCCESS: EXPERIMENT 'curio_q1' ran.", "[ARBITER] EXPERIMENT is not a legal move this cycle",
                "EXPERIMENT DOWNGRADED: 'curio_q1' failed 2x", "BLOCKED: no", ""):
        stub, calls = _stub(FIXED)
        assert S._curio_fix_once(stub, "curio_q1", CODE, raw) == raw
        assert calls["asked"] == [] and calls["ran"] == []


def test_the_switch_turns_it_off_without_asking(monkeypatch):
    stub, calls = _stub(FIXED)
    monkeypatch.setattr(stub, "_curio_fix_tries", lambda: 0)
    assert S._curio_fix_once(stub, "curio_q1", CODE, ERROR) == ERROR
    assert calls["asked"] == []
    import config
    assert config.CONFIG.project.curiosity_fix_attempts == 1


def test_a_model_that_cannot_answer_costs_nothing():
    stub, calls = _stub(FIXED)
    def boom(*a, **k):
        raise RuntimeError("model down")
    stub.brain.query_lm = boom
    assert S._curio_fix_once(stub, "curio_q1", CODE, ERROR) == ERROR and calls["ran"] == []


def test_unfence_takes_the_largest_block_and_drops_the_python_word():
    assert S._unfence("```python\nprint(1)\n```") == "print(1)"
    assert S._unfence("```\nx=1\n```\ntext\n```python\nx=1\nprint(x)\n```") == "x=1\nprint(x)"
    assert S._unfence("```python\nprint(2)") == "print(2)", "an unclosed fence: every fence line dropped"
    assert S._unfence("python\nprint(3)") == "print(3)"
    assert S._unfence("") == ""


def test_it_is_wired_right_after_the_first_run():
    src = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()
    i = src.index('f"EXPERIMENT: curio_{_cn} | {c_code}") or "")')
    after = src[i:i + 500]
    assert '_raw = self._curio_fix_once(f"curio_{_cn}", c_code, _raw)' in after
    assert "c_code = self._unfence(c_code)" in src
    assert src.count("re.findall(r\"```(?:[a-zA-Z]+)?") == 1, "one fence-stripper, not two"
