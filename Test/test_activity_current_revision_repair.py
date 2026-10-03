"""Pure CPU checks for the fictional history-to-current curriculum."""
from tools import activity_current_revision_repair as current


def test_disjoint_fictional_cases_and_native_oracles():
    counts = current.validate_splits()
    assert counts == {"training": 24, "held_out": 12,
                      "training_notebooks": 8, "held_out_notebooks": 4}
    train = current.training_cases()
    held = current.held_out_cases()
    assert not ({c.notebook.id for c in train} & {c.notebook.id for c in held})
    assert not ({c.request for c in train} & {c.request for c in held})
    for case in train + held:
        assert case.expected_tool == "read_activity"
        assert case.expected_args == {"identity": case.notebook.id}
        assert current.schemas_for(case)[0]["function"]["name"] in {
            "read_activity", "read_activity_history", "update_activity"}
        assert current.score_held_out_case(case, case.expected_output)["passed"] if case in held else True


def test_heldout_rejects_old_text_answer_and_wrong_tool():
    case = current.held_out_cases()[0]
    old_text = case.notebook.old_notebook
    result = current.score_held_out_case(case, old_text)
    assert not result["passed"] and not result["tool_choice"]
    wrong = "[TOOL_CALLS]read_activity_history[ARGS]{\"identity\":\"" + case.notebook.id + "\",\"revision\":1}"
    result = current.score_held_out_case(case, wrong)
    assert not result["passed"] and not result["tool_choice"]


def test_evaluator_uses_only_fictional_heldout_next_calls():
    outputs = {c.notebook.id: c.expected_output for c in current.held_out_cases()}

    def generate(messages, schemas):
        assert {s["function"]["name"] for s in schemas} == {
            "read_activity", "read_activity_history", "update_activity"}
        for identity, output in outputs.items():
            if identity in messages[1]["content"]:
                return output
        raise AssertionError("unknown fictional case")

    scored = current.evaluate_held_out(generate)
    assert scored["cases"] == 12 and scored["passed_rate"] == 1.0
