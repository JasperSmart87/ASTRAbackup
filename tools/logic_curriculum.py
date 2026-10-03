"""Small, synthetic logic curriculum with a separate held-out evaluation.

The oracle computes proofs from cited facts and rules. A retraction removes a
fact for the second answer. No private conversation or live state is read.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Callable


@dataclass(frozen=True)
class Fact:
    id: str
    atom: str


@dataclass(frozen=True)
class Rule:
    id: str
    premises: tuple[str, ...]
    conclusion: str


@dataclass(frozen=True)
class Case:
    id: str
    skill: str
    facts: tuple[Fact, ...]
    rules: tuple[Rule, ...]
    target: str
    retract: tuple[str, ...] = ()
    add_facts: tuple[Fact, ...] = ()


_TRAIN_WORDS = (
    ("amber", "birch", "copper", "dawn", "elm"),
    ("fern", "glade", "harbor", "iris", "jade"),
    ("kite", "linen", "moss", "north", "opal"),
    ("pearl", "quartz", "reed", "stone", "tulip"),
    ("umber", "violet", "willow", "xylem", "yarrow"),
    ("acorn", "brook", "clover", "drift", "ember"),
    ("frost", "grove", "heather", "islet", "juniper"),
    ("kelp", "lagoon", "marble", "nectar", "orbit"),
    ("petal", "quill", "river", "saffron", "timber"),
    ("urchin", "velvet", "wheat", "yonder", "zinc"),
)

_EVAL_WORDS = (
    ("pollen", "ripple", "slate", "thistle", "upland"),
    ("valley", "walnut", "xeric", "yellow", "zenith"),
    ("anchor", "beacon", "canopy", "delta", "estuary"),
    ("fable", "garnet", "hollow", "indigo", "jigsaw"),
    ("kernel", "larch", "meadow", "novel", "onyx"),
    ("prairie", "raven", "summit", "torrent", "underwood"),
)


def _train_case(family: str, words: tuple[str, ...], index: int) -> Case:
    a, b, c, d, _ = words
    cid = f"train-{family}-{index}"
    if family == "direct":
        return Case(cid, "deduction", (Fact("E1", a),),
                    (Rule("R1", (a,), b),), b)
    if family == "absent":
        return Case(cid, "deduction", (Fact("E1", d),),
                    (Rule("R1", (a,), b),), b)
    if family == "chain":
        return Case(cid, "deduction", (Fact("E1", a),),
                    (Rule("R1", (a,), b), Rule("R2", (b,), c)), c)
    if family == "join":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a, b), c),), c)
    if family == "retract":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", d)),
                    (Rule("R1", (a,), b),), b, retract=("E1",))
    if family == "add":
        return Case(cid, "revision", (Fact("E1", a),),
                    (Rule("R1", (a, b), c),), c,
                    add_facts=(Fact("E2", b),))
    if family == "irrelevant_join":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a, b), c), Rule("R2", (d,), words[4])), c)
    if family == "join_missing_left":
        return Case(cid, "deduction", (Fact("E1", b), Fact("E2", d)),
                    (Rule("R1", (a, b), c),), c)
    if family == "join_missing_right":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", d)),
                    (Rule("R1", (a, b), c), Rule("R2", (d,), words[4])), c)
    if family == "triple_join_missing":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", b),
                                       Fact("E3", words[4])),
                    (Rule("R1", (a, b, c), d),), d)
    if family == "nested_fork_missing":
        goal, noise = f"{a}_goal", f"{a}_noise"
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", d),
                                       Fact("E3", noise)),
                    (Rule("R1", (a,), b), Rule("R2", (c, d), words[4]),
                     Rule("R3", (b, words[4]), goal)), goal)
    if family == "retract_irrelevant":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", d)),
                    (Rule("R1", (a,), b),), b, retract=("E2",))
    if family == "add_irrelevant":
        return Case(cid, "revision", (Fact("E1", a),),
                    (Rule("R1", (a,), b),), b,
                    add_facts=(Fact("E2", d),))
    if family == "retract_chain":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", d)),
                    (Rule("R1", (a,), b), Rule("R2", (b,), c)), c,
                    retract=("E1",))
    if family == "add_chain_join":
        return Case(cid, "revision", (Fact("E1", a),),
                    (Rule("R1", (a,), b), Rule("R2", (b, c), d)), d,
                    add_facts=(Fact("E2", c),))
    if family == "retract_join":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a, b), c),), c, retract=("E2",))
    if family == "alternate_direct":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (b,), c)), c,
                    retract=("E1",))
    if family == "alternate_shortest":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (c,), d),
                     Rule("R3", (b,), d)), d, retract=("E2",))
    if family == "add_shorter_route":
        return Case(cid, "revision", (Fact("E1", a),),
                    (Rule("R1", (a,), c), Rule("R2", (c,), d),
                     Rule("R3", (b,), d)), d,
                    add_facts=(Fact("E2", b),))
    if family == "retract_alternate_unused":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (b,), c)), c,
                    retract=("E2",))
    if family == "replace_support":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a, b), c), Rule("R2", (d,), b)), c,
                    retract=("E2",), add_facts=(Fact("E3", d),))
    raise ValueError(f"unknown training family: {family}")


def _eval_case(family: str, words: tuple[str, ...], index: int) -> Case:
    a, b, c, d, e = words
    cid = f"eval-{family}-{index}"
    if family == "serial_join":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (c, b), d)), d)
    if family == "fork_join":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (b,), d),
                     Rule("R3", (c, d), e)), e)
    if family == "serial_join_missing":
        return Case(cid, "deduction", (Fact("E1", a), Fact("E2", e)),
                    (Rule("R1", (a,), c), Rule("R2", (c, b), d)), d)
    if family == "fork_join_missing":
        return Case(cid, "deduction", (Fact("E1", a),),
                    (Rule("R1", (a,), c), Rule("R2", (b,), d),
                     Rule("R3", (c, d), e)), e)
    if family == "alternate_route":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (b,), c),
                     Rule("R3", (c,), d)), d, retract=("E1",))
    if family == "late_branch":
        return Case(cid, "revision", (Fact("E1", a),),
                    (Rule("R1", (a,), c), Rule("R2", (b,), d),
                     Rule("R3", (c, d), e)), e,
                    add_facts=(Fact("E2", b),))
    if family == "retract_bridge":
        return Case(cid, "revision", (Fact("E1", a), Fact("E2", b)),
                    (Rule("R1", (a,), c), Rule("R2", (c, b), d)), d,
                    retract=("E2",))
    raise ValueError(f"unknown evaluation family: {family}")


def training_cases() -> list[Case]:
    families = ("direct", "absent", "chain", "join", "retract", "add",
                "irrelevant_join", "join_missing_left", "join_missing_right",
                "triple_join_missing", "nested_fork_missing",
                "retract_irrelevant", "add_irrelevant",
                "retract_chain", "add_chain_join", "retract_join",
                "alternate_direct", "alternate_shortest", "add_shorter_route",
                "retract_alternate_unused", "replace_support")
    return [_train_case(family, words, index)
            for family in families for index, words in enumerate(_TRAIN_WORDS)]


def held_out_cases() -> list[Case]:
    families = ("serial_join", "fork_join", "serial_join_missing",
                "fork_join_missing", "alternate_route", "late_branch",
                "retract_bridge")
    return [_eval_case(family, words, index)
            for family in families for index, words in enumerate(_EVAL_WORDS)]


def shape_signature(case: Case) -> tuple[object, ...]:
    """Rule graph, initial support, and update shape with entity names removed."""
    atoms: dict[str, int] = {}

    def number(atom: str) -> int:
        if atom not in atoms:
            atoms[atom] = len(atoms)
        return atoms[atom]

    rules = tuple((tuple(number(a) for a in r.premises), number(r.conclusion))
                  for r in case.rules)
    facts = tuple(number(f.atom) for f in case.facts)
    added = tuple(number(f.atom) for f in case.add_facts)
    fact_positions = {f.id: i for i, f in enumerate(case.facts)}
    retracted = tuple(fact_positions[eid] for eid in case.retract)
    return rules, facts, number(case.target), retracted, added


def validate_splits() -> dict[str, int]:
    """Check all generated cases before a corpus is used for training."""
    train, held = training_cases(), held_out_cases()
    all_cases = train + held
    ids = [case.id for case in all_cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case ID")
    for case in all_cases:
        source_ids = [f.id for f in case.facts + case.add_facts]
        rule_ids = [r.id for r in case.rules]
        if (len(source_ids + rule_ids) != len(set(source_ids + rule_ids))
                or not set(case.retract) <= {f.id for f in case.facts}):
            raise ValueError(f"invalid source IDs in {case.id}")
    train_shapes = {shape_signature(case) for case in train}
    held_shapes = {shape_signature(case) for case in held}
    if train_shapes & held_shapes:
        raise ValueError("training and held-out rule shapes overlap")
    train_atoms = {a for case in train for a in _case_atoms(case)}
    held_atoms = {a for case in held for a in _case_atoms(case)}
    if train_atoms & held_atoms:
        raise ValueError("training and held-out entity names overlap")
    return {"training": len(train), "held_out": len(held),
            "training_shapes": len(train_shapes), "held_out_shapes": len(held_shapes)}


def _case_atoms(case: Case) -> set[str]:
    return ({f.atom for f in case.facts + case.add_facts}
            | {a for r in case.rules for a in (*r.premises, r.conclusion)}
            | {case.target})


def _proofs(facts: tuple[Fact, ...], rules: tuple[Rule, ...]) -> dict[str, tuple[str, ...]]:
    """Forward-chain positive rules; keep the shortest, then lexical proof."""
    proofs: dict[str, tuple[str, ...]] = {}

    def better(candidate: tuple[str, ...], old: tuple[str, ...] | None) -> bool:
        return old is None or (len(candidate), candidate) < (len(old), old)

    for fact in facts:
        candidate = (fact.id,)
        if better(candidate, proofs.get(fact.atom)):
            proofs[fact.atom] = candidate
    changed = True
    while changed:
        changed = False
        for rule in rules:
            if not all(atom in proofs for atom in rule.premises):
                continue
            used = {rule.id}
            for atom in rule.premises:
                used.update(proofs[atom])
            candidate = tuple(sorted(used))
            if better(candidate, proofs.get(rule.conclusion)):
                proofs[rule.conclusion] = candidate
                changed = True
    return proofs


def _answer(proof: tuple[str, ...] | None) -> dict[str, object]:
    return {"status": "proven" if proof else "not_proven",
            "sources": list(proof or ())}


def oracle(case: Case) -> dict[str, object]:
    """Return the expected answer, including exact supporting source IDs."""
    before = _answer(_proofs(case.facts, case.rules).get(case.target))
    active = tuple(f for f in case.facts if f.id not in case.retract) + case.add_facts
    after = _answer(_proofs(active, case.rules).get(case.target))
    return {"before": before, "after": after, "revised": before != after}


def prompt(case: Case) -> str:
    facts = "\n".join(f"{f.id}: {f.atom}" for f in case.facts)
    rules = "\n".join(
        f"{r.id}: IF {' AND '.join(r.premises)} THEN {r.conclusion}"
        for r in case.rules)
    changes = [*(f"RETRACT {eid}" for eid in case.retract),
               *(f"ADD {f.id}: {f.atom}" for f in case.add_facts)]
    update = "; ".join(changes) if changes else "none"
    return (
        "Prove target from facts and IF rules (all IF items required). "
        "Compare before and after Update; RETRACT deletes, ADD adds. "
        "Proof means status=proven; no proof means status=not_proven, not false. "
        "Return JSON with before/after "
        "{status,sources} and revised. Sources are sorted IDs of fewest "
        "supporting facts/rules (ties alphabetical), or []. "
        "revised iff before != after.\n"
        f"Facts:\n{facts}\nRules:\n{rules}\nUpdate: {update}\n"
        f"Target: {case.target}"
    )


def build_training_pairs() -> list[dict[str, str]]:
    validate_splits()
    return [{"kind": "reasoning", "skill": case.skill, "case_id": case.id,
             "prompt": prompt(case),
             "completion": json.dumps(oracle(case), separators=(",", ":"))}
            for case in training_cases()]


def score_answer(case: Case, answer: str) -> dict[str, bool]:
    """Exact result and proof checks reject guessed status or invented sources."""
    try:
        parsed = json.loads(answer.strip())
    except (ValueError, TypeError, AttributeError):
        parsed = None
    expected = oracle(case)
    valid_shape = isinstance(parsed, dict) and set(parsed) == set(expected)
    before = valid_shape and parsed.get("before") == expected["before"]
    after = valid_shape and parsed.get("after") == expected["after"]
    revised = valid_shape and type(parsed.get("revised")) is bool and parsed["revised"] == expected["revised"]
    return {"correct": bool(before and after and revised),
            "before": bool(before), "after": bool(after), "revision": bool(revised)}


def evaluate(generate_fn: Callable[[str], str]) -> dict[str, object]:
    """Score a model on held-out graph shapes; failed calls count as incorrect."""
    validate_splits()
    results = []
    for case in held_out_cases():
        try:
            response = generate_fn(prompt(case))
        except Exception:
            response = ""
        score = score_answer(case, response)
        results.append({"id": case.id, "skill": case.skill, **score})
    per_skill = {}
    for skill in ("deduction", "revision"):
        subset = [row for row in results if row["skill"] == skill]
        per_skill[skill] = sum(row["correct"] for row in subset) / len(subset)
    return {"accuracy": sum(row["correct"] for row in results) / len(results),
            "per_skill": per_skill, "n": len(results), "per_case": results}


__all__ = ["Fact", "Rule", "Case", "training_cases", "held_out_cases",
           "shape_signature", "validate_splits", "oracle", "prompt",
           "build_training_pairs", "score_answer", "evaluate"]
