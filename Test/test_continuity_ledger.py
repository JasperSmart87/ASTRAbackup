import json

from continuity import ContinuityLedger, derive_obligation, format_obligation_for_prompt
import continuity as continuity_module
from outcome import Outcome


def test_code_bug_detected_becomes_self_improve_obligation():
    """AASI detect→SI: durable CODE_BUG_DETECTED history elevates self_improve."""
    history = [
        "Step 1 [READ]: warm",
        "Step 2 [READ]: warm",
        "Step 3 [EXPERIMENT]: some prior work",
        "Step 3 [CODE_BUG_DETECTED]: ImportError firing on consecutive cycles "
        "in the execution pipeline. SELF_IMPROVE required (not another EXPERIMENT).",
    ]
    obligation = derive_obligation(history)
    assert obligation is not None
    assert obligation["mode"] == "self_improve"
    assert "ImportError" in obligation["error_type"] or "ImportError" in obligation.get("note", "")
    assert obligation["required_next_move"].startswith("SELF_IMPROVE:")
    prompt = format_obligation_for_prompt(obligation)
    assert "SELF_IMPROVE" in prompt
    assert "three steps" in prompt.lower() or "Step 1" in prompt


def test_repair_failure_becomes_active_obligation():
    # Ticket 4: only forged instruments (astra_tools) open mode=repair.
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
        "ERROR: EXPERIMENT 'tool_probe' failed (attempt 1/2).\n"
        "RUN OUTPUT:\nTraceback (most recent call last):\n"
        "  File \"astra_tools/fractals.py\", line 9, in <module>\n"
        "RuntimeError: boom\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n"
        "  Exception : RuntimeError: boom\n"
        "  Source    : raise RuntimeError('boom')\n"
        "[OUTCOME]: RUNTIME_FAILED"
    ]

    obligation = derive_obligation(history)

    assert obligation["mode"] == "repair"
    assert obligation["filename"] in ("fractals.py", "astra_tools/fractals.py")
    assert "RuntimeError: boom" in obligation["exception"]
    assert obligation["required_next_move"].startswith("PATCH: fractals.py")
    prompt = format_obligation_for_prompt(obligation)
    assert "ACTIVE OBLIGATION: REPAIR" in prompt
    assert "Do not rotate projects" in prompt or "The obligation stays open until" in prompt   # ASTRA_REAPPRAISE_WORDING


def test_repair_obligation_resolves_after_patch():
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
        "File      : paper/experiments/exp_demo.py\n[OUTCOME]: RUNTIME_FAILED",
        "Step 4 [PATCH]: PATCH: exp_demo.py | raise RuntimeError('boom') | print('ok') "
        "-> SUCCESS: patched.",
    ]

    assert derive_obligation(history) is None


def test_repair_obligation_survives_failed_patch_and_unrelated_paper_move():
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
        "File      : astra_tools/fractals.py\n[OUTCOME]: RUNTIME_FAILED",
        "Step 4 [PATCH]: PATCH: fractals.py | raise RuntimeError('boom') | print('ok') "
        "-> ERROR: old line not found.",
        "Step 4 [SYNTHESIZE]: SYNTHESIZE: A vague adjacent idea -> "
        "SUCCESS: synthesized connection.",
    ]

    obligation = derive_obligation(history)

    assert obligation["mode"] == "repair"
    assert obligation["filename"] in ("fractals.py", "astra_tools/fractals.py")
    assert obligation["required_next_move"].startswith("PATCH: fractals.py")


def test_repair_obligation_survives_failed_record_or_verify_attempt():
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
        "File      : astra_tools/fractals.py\n[OUTCOME]: RUNTIME_FAILED",
        "Step 4 [RECORD]: RECORD: C1 | attempted evidence | experiment -> "
        "ERROR: no claim C1",
        "Step 4 [VERIFY]: VERIFY: C1 -> ERROR: no claim C1",
    ]

    obligation = derive_obligation(history)

    assert obligation["mode"] == "repair"
    assert obligation["filename"] in ("fractals.py", "astra_tools/fractals.py")


def test_repair_obligation_chains_to_record_after_successful_target_experiment_rerun():
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
        "File      : paper/experiments/exp_demo.py\n[OUTCOME]: RUNTIME_FAILED",
        "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "SUCCESS: EXPERIMENT 'exp_demo' ran.\nSTDOUT: t=0.42\n[OUTCOME]: EXPERIMENT_RAN",
    ]

    obligation = derive_obligation(history)

    assert obligation["mode"] == "record_experiment"
    assert obligation["experiment"] == "exp_demo"


def test_successful_experiment_without_claim_requires_hypothesis_first():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran (saved as paper/experiments/exp_signal.py). "
        # a recordable number is required since the 2026-07-31
        # no-phantom-RECORD fix
        "STDOUT: signal_mean=0.83\n"
        "RESULT_REF: paper/figures/exp_signal_result.json.\n"
        "[OUTCOME]: EXPERIMENT_RAN"
    ]

    obligation = derive_obligation(history)

    assert obligation["mode"] == "record_experiment"
    assert obligation["experiment"] == "exp_signal"
    assert obligation["result_ref"] == "paper/figures/exp_signal_result.json"
    assert obligation["claim_id"] == ""
    assert obligation["required_next_move"].startswith("HYPOTHESIZE:")


def test_successful_experiment_requires_record_until_recorded():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
        "SUCCESS: EXPERIMENT 'exp_c1_signal' ran (saved as paper/experiments/exp_c1_signal.py). "
        "STDOUT: signal=1.7\n"
        "RESULT_REF: paper/figures/exp_c1_signal_result.json.\n"
        "[OUTCOME]: EXPERIMENT_RAN"
    ]
    claims = [{
        "id": "C1",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "record_experiment"
    assert obligation["experiment"] == "exp_c1_signal"
    assert obligation["result_ref"] == "paper/figures/exp_c1_signal_result.json"
    assert obligation["required_next_move"].startswith("RECORD: C1 |")

    history.append(
        "Step 3 [RECORD]: RECORD: C1 | signal increased | experiment -> "
        "SUCCESS: recorded experiment evidence on C1."
    )
    claims[0]["evidence"] = [{"kind": "experiment", "ref": "signal increased"}]
    next_obligation = derive_obligation(history, claims=claims)
    assert next_obligation["mode"] == "verify_claim"
    assert next_obligation["claim_id"] == "C1"


def test_failed_record_attempt_does_not_clear_experiment_obligation():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
        "SUCCESS: EXPERIMENT 'exp_c1_signal' ran (saved as paper/experiments/exp_c1_signal.py). "
        "RESULT_REF: paper/figures/exp_c1_signal_result.json.\n"
        "=== RUN paper/experiments/exp_c1_signal.py -> SUCCESS (rc=0) ===\n"
        "STDOUT:\n"
        "mean=0.42\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 3 [RECORD]: RECORD: C1 | actual result from latest experiment | experiment -> "
        "ERROR: no claim C1",
    ]
    claims = [{
        "id": "C1",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "record_experiment"
    assert obligation["experiment"] == "exp_c1_signal"
    assert obligation["result_ref"] == "paper/figures/exp_c1_signal_result.json"
    assert obligation["required_next_move"] == "RECORD: C1 | mean=0.42 | experiment"


def test_rejected_record_attempt_does_not_clear_experiment_obligation():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
        "SUCCESS: EXPERIMENT 'exp_c1_signal' ran.\n"
        "STDOUT:\n"
        "delta=0.11\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 3 [REJECTED / CONTINUITY]: RECORD: C1 | actual result from latest experiment | "
        "experiment -> placeholder evidence rejected.",
    ]
    claims = [{
        "id": "C1",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "record_experiment"
    assert obligation["required_next_move"] == "RECORD: C1 | delta=0.11 | experiment"


def test_unrelated_successful_record_does_not_clear_experiment_obligation():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
        "SUCCESS: EXPERIMENT 'exp_c1_signal' ran.\n"
        "STDOUT:\n"
        "delta=0.11\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 3 [RECORD]: RECORD: C9 | unrelated observation | experiment -> "
        "SUCCESS: recorded experiment evidence on C9 (conf now 0.40).",
    ]
    claims = [{
        "id": "C1",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "record_experiment"
    assert obligation["claim_id"] == "C1"
    assert obligation["required_next_move"] == "RECORD: C1 | delta=0.11 | experiment"


def test_matching_result_record_on_nonfirst_claim_clears_experiment_obligation():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran.\n"
        "STDOUT:\n"
        "delta=0.11\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 3 [RECORD]: RECORD: C2 | delta=0.11 | experiment -> "
        "SUCCESS: recorded experiment evidence on C2 (conf now 0.40).",
    ]
    claims = [
        {
            "id": "C1",
            "text": "an older open claim still needs evidence",
            "status": "hypothesis",
            "evidence": [],
        },
        {
            "id": "C2",
            "text": "signal rises",
            "status": "hypothesis",
            "evidence": [{"kind": "experiment", "ref": "delta=0.11"}],
        },
    ]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "gather_evidence"
    assert obligation["claim_id"] == "C1"


def test_successful_record_for_matching_claim_and_kind_clears_experiment_obligation():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran.\n"
        "STDOUT:\n"
        "delta=0.11\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 3 [RECORD]: RECORD: C1 | delta=0.11 | experiment -> "
        "SUCCESS: recorded experiment evidence on C1 (conf now 0.40).",
    ]
    claims = [{
        "id": "C1",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [{"kind": "experiment", "ref": "delta=0.11"}],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "verify_claim"
    assert obligation["claim_id"] == "C1"


def test_successful_experiment_record_obligation_uses_stdout_result_hint():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c5_signal -> "
        "SUCCESS: EXPERIMENT 'exp_c5_signal' ran (saved as paper/experiments/exp_c5_signal.py). "
        "RESULT_REF: paper/figures/exp_c5_signal.json.\n"
        "=== RUN paper/experiments/exp_c5_signal.py -> SUCCESS (rc=0) ===\n"
        "STDOUT:\n"
        "mean=0.42\n"
        "delta=0.11\n"
        "[OUTCOME]: EXPERIMENT_RAN"
    ]
    claims = [{
        "id": "C5",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "record_experiment"
    assert obligation["result_hint"] == "mean=0.42 ; delta=0.11"
    assert obligation["required_next_move"] == (
        "RECORD: C5 | mean=0.42 ; delta=0.11 | experiment"
    )
    prompt = format_obligation_for_prompt(obligation)
    assert "Result ref: paper/figures/exp_c5_signal.json" in prompt
    assert "Result hint: mean=0.42 ; delta=0.11" in prompt


def test_successful_experiment_record_obligation_uses_open_claim_id():
    history = [
        "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c7_signal -> "
        "SUCCESS: EXPERIMENT 'exp_c7_signal' ran.\nSTDOUT: signal=2.4\n[OUTCOME]: EXPERIMENT_RAN"
    ]
    claims = [{
        "id": "C7",
        "text": "signal rises",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "record_experiment"
    assert obligation["claim_id"] == "C7"
    assert obligation["required_next_move"].startswith("RECORD: C7 |")


def test_successful_research_requires_cite_until_cited():
    history = [
        "Step 2 [RESEARCH]: RESEARCH: topology attention source -> "
        "[Paper title]: Useful topology result - https://example.test/paper"
    ]
    claims = [{
        "id": "C2",
        "text": "attention has a topological signature",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "cite_research"
    assert obligation["claim_id"] == "C2"
    assert obligation["query"] == "topology attention source"
    assert obligation["source_hint"] == "Paper title - Useful topology result - https://example.test/paper"
    assert obligation["required_next_move"] == (
        "CITE: C2 | Paper title - Useful topology result - https://example.test/paper"
    )
    prompt = format_obligation_for_prompt(obligation)
    assert "ACTIVE OBLIGATION: CITE RESEARCH FINDING" in prompt
    assert "Source hint: Paper title - Useful topology result - https://example.test/paper" in prompt

    history.append(
        "Step 3 [CITE]: CITE: C2 | Paper title - https://example.test/paper -> "
        "SUCCESS: cited 'Paper title' on C2."
    )
    claims[0]["evidence"] = [{"kind": "literature", "ref": "Paper title"}]
    next_obligation = derive_obligation(history, claims=claims)
    assert next_obligation["mode"] == "verify_claim"
    assert next_obligation["required_next_move"] == "VERIFY: C2"


def test_successful_research_without_claim_requires_hypothesis_first():
    history = [
        "Step 2 [RESEARCH]: RESEARCH: topology attention source -> "
        "[Paper title]: Useful topology result - https://example.test/paper"
    ]

    obligation = derive_obligation(history, claims=[])

    assert obligation["mode"] == "cite_research"
    assert obligation["claim_id"] == ""
    assert obligation["source_hint"] == "Paper title - Useful topology result - https://example.test/paper"
    assert obligation["required_next_move"].startswith("HYPOTHESIZE:")
    assert "Paper title" in obligation["required_next_move"]


def test_failed_cite_attempt_does_not_clear_research_obligation():
    history = [
        "Step 2 [RESEARCH]: RESEARCH: topology attention source -> "
        "[Paper title]: Useful topology result - https://example.test/paper",
        "Step 3 [CITE]: CITE: C2 | Paper title - https://example.test/paper -> "
        "ERROR: no claim C2",
    ]
    claims = [{
        "id": "C2",
        "text": "attention has a topological signature",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "cite_research"
    assert obligation["claim_id"] == "C2"
    assert obligation["source_hint"] == "Paper title - Useful topology result - https://example.test/paper"
    assert obligation["required_next_move"] == (
        "CITE: C2 | Paper title - Useful topology result - https://example.test/paper"
    )


def test_rejected_cite_attempt_does_not_clear_research_obligation():
    history = [
        "Step 2 [RESEARCH]: RESEARCH: topology attention source -> "
        "[Paper title]: Useful topology result - https://example.test/paper",
        "Step 3 [REJECTED / CONTINUITY]: CITE: C2 | actual source or finding from latest research "
        "-> placeholder citation rejected.",
    ]
    claims = [{
        "id": "C2",
        "text": "attention has a topological signature",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "cite_research"
    assert obligation["required_next_move"] == (
        "CITE: C2 | Paper title - Useful topology result - https://example.test/paper"
    )


def test_unrelated_successful_cite_does_not_clear_research_obligation():
    history = [
        "Step 2 [RESEARCH]: RESEARCH: topology attention source -> "
        "[Paper title]: Useful topology result - https://example.test/paper",
        "Step 3 [CITE]: CITE: C9 | Other title - https://example.test/other -> "
        "SUCCESS: cited 'Other title - https://example.test/other' on C9.",
    ]
    claims = [{
        "id": "C2",
        "text": "attention has a topological signature",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "cite_research"
    assert obligation["claim_id"] == "C2"
    assert obligation["required_next_move"] == (
        "CITE: C2 | Paper title - Useful topology result - https://example.test/paper"
    )


def test_successful_cite_for_matching_claim_and_source_clears_research_obligation():
    history = [
        "Step 2 [RESEARCH]: RESEARCH: topology attention source -> "
        "[Paper title]: Useful topology result - https://example.test/paper",
        "Step 3 [CITE]: CITE: C2 | Paper title - https://example.test/paper -> "
        "SUCCESS: cited 'Paper title - https://example.test/paper' on C2.",
    ]
    claims = [{
        "id": "C2",
        "text": "attention has a topological signature",
        "status": "hypothesis",
        "evidence": [{"kind": "literature", "ref": "Paper title"}],
    }]

    obligation = derive_obligation(history, claims=claims)

    assert obligation["mode"] == "verify_claim"
    assert obligation["claim_id"] == "C2"


def test_open_claim_without_evidence_requires_gather_evidence():
    claims = [{
        "id": "C3",
        "text": "symbolic traces expose a stable attention invariant",
        "status": "hypothesis",
        "evidence": [],
    }]

    obligation = derive_obligation([], claims=claims, project_title="Attention invariants")

    assert obligation["mode"] == "gather_evidence"
    assert obligation["claim_id"] == "C3"
    # Run 46 (Bug P): the query now targets the CLAIM text, not a
    # title+claim mashup that truncated mid-word and fed the fallback loop.
    assert obligation["required_next_move"].startswith(
        "RESEARCH: symbolic traces expose a stable attention invariant")
    prompt = format_obligation_for_prompt(obligation)
    assert "ACTIVE OBLIGATION: GATHER EVIDENCE" in prompt
    assert "Do not rotate projects" in prompt or "The obligation stays open until" in prompt   # ASTRA_REAPPRAISE_WORDING


def test_uncertain_claim_with_evidence_requires_more_evidence_not_reverify():
    claims = [{
        "id": "C4",
        "text": "attention traces contain a stable invariant",
        "status": "uncertain",
        "confidence": 0.52,
        "evidence": [{"kind": "literature", "ref": "mixed source"}],
    }]

    obligation = derive_obligation([], claims=claims, project_title="Attention invariants")

    assert obligation["mode"] == "gather_evidence"
    assert obligation["claim_id"] == "C4"
    assert obligation["evidence_count"] == 1
    assert obligation["reason"] == "existing evidence is inconclusive"
    # Run 46 (Bug P): claim-only query, no project-title contamination.
    assert obligation["required_next_move"].startswith(
        "RESEARCH: additional evidence for attention traces"
    )
    prompt = format_obligation_for_prompt(obligation)
    assert "Reason: existing evidence is inconclusive" in prompt
    assert "Evidence count: 1" in prompt
    assert "VERIFY: C4" not in prompt


def test_ledger_records_bounded_events_and_active_obligation(tmp_path, monkeypatch):
    # B4: an empty SI queue elevates mode=self_improve by design;
    # this test is about the ledger's bounds and derived obligation.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    ledger = ContinuityLedger(str(tmp_path))
    project = {
        "title": "Continuity Test",
        "step": 3,
        "history": [
            "Step 2 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran.\nSTDOUT: signal_mean=0.83\n[OUTCOME]: EXPERIMENT_RAN"
        ],
    }
    outcome = Outcome(
        label="EXPERIMENT_RAN",
        success=True,
        command_verb="EXPERIMENT",
        summary="ran",
    )

    for i in range(205):
        ledger.record_cycle(
            command=f"EXPERIMENT: exp_signal_{i}",
            outcome=outcome,
            project=project,
            history=project["history"],
            claims=[],
        )

    data = json.loads((tmp_path / "continuity" / "ledger.json").read_text(encoding="utf-8"))
    assert len(data["events"]) == 200
    assert data["active_obligation"]["mode"] == "record_experiment"
