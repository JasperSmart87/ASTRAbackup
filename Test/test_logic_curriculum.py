"""Synthetic proofs are derived, split, and scored without live memory."""

import json
from dataclasses import replace
from itertools import combinations

from tools import logic_curriculum as logic


def _case(family, split="train"):
    cases = logic.training_cases() if split == "train" else logic.held_out_cases()
    return next(case for case in cases if case.id == f"{split}-{family}-0")


def test_corpus_is_deterministic_and_has_disjoint_graphs_and_entities():
    counts = logic.validate_splits()
    assert counts == {"training": 210, "held_out": 42,
                      "training_shapes": 21, "held_out_shapes": 7}
    pairs = logic.build_training_pairs()
    assert pairs == logic.build_training_pairs()
    assert len(pairs) == 210
    assert {pair["kind"] for pair in pairs} == {"reasoning"}
    assert {pair["skill"] for pair in pairs} == {"deduction", "revision"}
    assert all(json.loads(pair["completion"])["before"]["status"] in
               ("proven", "not_proven") for pair in pairs)
    assert not {p["prompt"] for p in pairs} & {logic.prompt(c) for c in logic.held_out_cases()}


def test_oracle_derives_proof_and_treats_missing_premise_as_unknown():
    assert logic.oracle(_case("direct")) == {
        "before": {"status": "proven", "sources": ["E1", "R1"]},
        "after": {"status": "proven", "sources": ["E1", "R1"]},
        "revised": False,
    }
    assert logic.oracle(_case("chain"))["after"]["sources"] == ["E1", "R1", "R2"]
    assert logic.oracle(_case("join"))["after"]["sources"] == ["E1", "E2", "R1"]
    assert logic.oracle(_case("absent"))["after"] == {
        "status": "not_proven", "sources": []}


def test_negative_deduction_cases_require_the_missing_premise():
    missing_by_family = {
        "join_missing_left": lambda case: case.rules[0].premises[0],
        "join_missing_right": lambda case: case.rules[0].premises[1],
        "triple_join_missing": lambda case: case.rules[0].premises[2],
        "nested_fork_missing": lambda case: case.rules[1].premises[0],
    }
    expected_proofs = {
        "join_missing_left": ["E1", "E4", "R1"],
        "join_missing_right": ["E1", "E4", "R1"],
        "triple_join_missing": ["E1", "E2", "E4", "R1"],
        "nested_fork_missing": ["E1", "E2", "E4", "R1", "R2", "R3"],
    }
    for family, missing_atom in missing_by_family.items():
        case = _case(family)
        answer = logic.oracle(case)
        assert answer == {
            "before": {"status": "not_proven", "sources": []},
            "after": {"status": "not_proven", "sources": []},
            "revised": False,
        }
        completed = replace(case, add_facts=(logic.Fact("E4", missing_atom(case)),))
        assert logic.oracle(completed)["after"]["sources"] == expected_proofs[family]


def test_oracle_revises_result_and_provenance_after_new_evidence():
    retracted = logic.oracle(_case("retract"))
    assert retracted["before"]["status"] == "proven"
    assert retracted["after"] == {"status": "not_proven", "sources": []}
    assert retracted["revised"] is True
    added = logic.oracle(_case("add"))
    assert added["before"]["status"] == "not_proven"
    assert added["after"]["sources"] == ["E1", "E2", "R1"]
    assert added["revised"] is True
    for family in ("retract_irrelevant", "add_irrelevant"):
        result = logic.oracle(_case(family))
        assert result["before"] == result["after"]
        assert result["revised"] is False

    alternate = logic.oracle(_case("alternate_route", "eval"))
    assert alternate["before"] == {
        "status": "proven", "sources": ["E1", "R1", "R3"]}
    assert alternate["after"] == {
        "status": "proven", "sources": ["E2", "R2", "R3"]}
    assert alternate["revised"] is True  # belief held; evidence basis changed
    late = logic.oracle(_case("late_branch", "eval"))
    assert late["before"]["status"] == "not_proven"
    assert late["after"]["sources"] == ["E1", "E2", "R1", "R2", "R3"]
    bridge = logic.oracle(_case("retract_bridge", "eval"))
    assert bridge["before"]["sources"] == ["E1", "E2", "R1", "R2"]
    assert bridge["after"] == {"status": "not_proven", "sources": []}
    assert bridge["revised"] is True


def test_training_revisions_cover_retraction_addition_and_alternate_proofs():
    for family in ("retract_chain", "retract_join"):
        result = logic.oracle(_case(family))
        assert result["before"]["status"] == "proven"
        assert result["after"] == {"status": "not_proven", "sources": []}
        assert result["revised"] is True

    added = logic.oracle(_case("add_chain_join"))
    assert added["before"] == {"status": "not_proven", "sources": []}
    assert added["after"]["sources"] == ["E1", "E2", "R1", "R2"]

    direct = logic.oracle(_case("alternate_direct"))
    assert direct["before"]["sources"] == ["E1", "R1"]
    assert direct["after"]["sources"] == ["E2", "R2"]
    assert direct["revised"] is True

    shorter_retracted = logic.oracle(_case("alternate_shortest"))
    assert shorter_retracted["before"]["sources"] == ["E2", "R3"]
    assert shorter_retracted["after"]["sources"] == ["E1", "R1", "R2"]
    shorter_added = logic.oracle(_case("add_shorter_route"))
    assert shorter_added["before"]["sources"] == ["E1", "R1", "R2"]
    assert shorter_added["after"]["sources"] == ["E2", "R3"]

    unused = logic.oracle(_case("retract_alternate_unused"))
    assert unused["before"] == unused["after"] == {
        "status": "proven", "sources": ["E1", "R1"]}
    assert unused["revised"] is False

    replaced = logic.oracle(_case("replace_support"))
    assert replaced["before"]["sources"] == ["E1", "E2", "R1"]
    assert replaced["after"]["sources"] == ["E1", "E3", "R1", "R2"]
    assert replaced["revised"] is True


def _exhaustive_shortest_proof(case, active_facts):
    """Independent reference: try source sets by size and lexical order."""
    items = {item.id: item for item in (*active_facts, *case.rules)}
    for size in range(1, len(items) + 1):
        for subset in combinations(sorted(items), size):
            known = {items[source].atom for source in subset
                     if isinstance(items[source], logic.Fact)}
            selected_rules = [items[source] for source in subset
                              if isinstance(items[source], logic.Rule)]
            while True:
                derived = {rule.conclusion for rule in selected_rules
                           if set(rule.premises) <= known}
                if derived <= known:
                    break
                known |= derived
            if case.target in known:
                return list(subset)
    return []


def test_oracle_matches_exhaustive_shortest_proof_for_every_case():
    for case in (*logic.training_cases(), *logic.held_out_cases()):
        answer = logic.oracle(case)
        before = _exhaustive_shortest_proof(case, case.facts)
        after_facts = (tuple(f for f in case.facts if f.id not in case.retract)
                       + case.add_facts)
        after = _exhaustive_shortest_proof(case, after_facts)
        assert answer["before"]["sources"] == before, case.id
        assert answer["after"]["sources"] == after, case.id
        assert answer["revised"] == (answer["before"] != answer["after"]), case.id


def test_held_out_deduction_checks_missing_premises_not_just_yes_answers():
    for family in ("serial_join_missing", "fork_join_missing"):
        answer = logic.oracle(_case(family, "eval"))
        assert answer["before"] == {"status": "not_proven", "sources": []}
        assert answer["after"] == answer["before"]
    deductions = [logic.oracle(c)["after"]["status"]
                  for c in logic.held_out_cases() if c.skill == "deduction"]
    assert deductions.count("proven") == deductions.count("not_proven") == 12


def test_score_rejects_wrong_conclusion_made_up_source_and_false_revision():
    case = _case("alternate_route", "eval")
    correct = logic.oracle(case)
    assert logic.score_answer(case, json.dumps(correct))["correct"]
    bad = json.loads(json.dumps(correct))
    bad["after"]["sources"].append("E999")
    assert not logic.score_answer(case, json.dumps(bad))["correct"]
    bad = json.loads(json.dumps(correct))
    bad["after"]["status"] = "not_proven"
    assert not logic.score_answer(case, json.dumps(bad))["correct"]
    bad = json.loads(json.dumps(correct))
    bad["revised"] = False
    assert not logic.score_answer(case, json.dumps(bad))["correct"]
    assert not logic.score_answer(case, "I think it is proven")["correct"]


def test_held_out_evaluation_scores_both_skills_and_failed_calls():
    expected = {logic.prompt(case): json.dumps(logic.oracle(case))
                for case in logic.held_out_cases()}
    perfect = logic.evaluate(expected.__getitem__)
    assert perfect["n"] == 42 and perfect["accuracy"] == 1.0
    assert perfect["per_skill"] == {"deduction": 1.0, "revision": 1.0}

    deduction = _case("serial_join", "eval")
    revision = _case("late_branch", "eval")
    expected[logic.prompt(deduction)] = '{"wrong":true}'
    expected[logic.prompt(revision)] = "not JSON"
    imperfect = logic.evaluate(expected.__getitem__)
    assert imperfect["accuracy"] == 40 / 42
    assert imperfect["per_skill"] == {"deduction": 23 / 24, "revision": 17 / 18}
    assert sum(not row["correct"] for row in imperfect["per_case"]) == 2

    def fails(_prompt):
        raise RuntimeError("model unavailable")

    failed = logic.evaluate(fails)
    assert failed["accuracy"] == 0.0


def test_held_out_gate_detects_a_model_that_always_says_proven():
    answers = {logic.prompt(c): logic.oracle(c) for c in logic.held_out_cases()}

    def affirmative_answer(question):
        answer = json.loads(json.dumps(answers[question]))
        answer["before"]["status"] = "proven"
        answer["after"]["status"] = "proven"
        return json.dumps(answer)

    score = logic.evaluate(affirmative_answer)
    assert score["accuracy"] == 18 / 42
    assert score["per_skill"]["deduction"] == .5


def test_cyclic_rule_without_ground_fact_never_proves_itself():
    case = logic.Case("cycle", "deduction", (),
                      (logic.Rule("R1", ("a",), "b"),
                       logic.Rule("R2", ("b",), "a")), "a")
    assert logic.oracle(case)["before"] == {"status": "not_proven", "sources": []}
