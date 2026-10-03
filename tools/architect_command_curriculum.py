"""Independent, preflight-checked Architect command-emission SFT cases.

The 100 existing format probes are an external held-out test.  This curriculum
uses different fictional task families, claim IDs, paths and wording.  Four
whole families are eligible for training; a fifth is reserved here as an
additional family-level check.  Validation calls the real command preflight
against a temporary synthetic workspace but never executes a command.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import tempfile
from typing import Any

from command_model import KNOWN_VERBS, parse_command, preflight_command


LOCAL_SYSTEM_PROMPT = "You are ASTRA. Emit one legal FINAL COMMAND line only."
_SPLIT_SALT = "astra-architect-command-v1"


@dataclass(frozen=True)
class Family:
    id: str
    subject: str
    slug: str
    readings: tuple[int, int, int]
    claim_id: str
    source: str

    @property
    def mean(self) -> int:
        return sum(self.readings) // 3

    @property
    def calibration(self) -> str:
        return f"paper/scratch/{self.slug}_calibration.py"

    @property
    def observation(self) -> str:
        return f"paper/scratch/{self.slug}_observation.txt"


_FAMILIES: tuple[Family, ...] = (
    Family("coastal-water", "coastal salinity", "coastal_salinity", (4, 6, 8),
           "F31", "a tide-station field report"),
    Family("garden-frost", "garden frost", "garden_frost", (2, 4, 6),
           "G42", "a horticultural station bulletin"),
    Family("bird-calls", "dawn bird calls", "dawn_bird_calls", (5, 7, 9),
           "B53", "an acoustic field catalogue"),
    Family("kiln-heat", "kiln heat", "kiln_heat", (7, 9, 11),
           "K64", "a ceramic workshop log"),
    Family("loom-tension", "loom tension", "loom_tension", (8, 10, 12),
           "L75", "a textile workshop register"),
)


def family_split() -> dict[str, tuple[str, ...]]:
    ranked = sorted(_FAMILIES, key=lambda family: hashlib.sha256(
        f"{_SPLIT_SALT}:{family.id}".encode("utf-8")).hexdigest())
    return {"training": tuple(f.id for f in ranked[:-1]),
            "held_out": (ranked[-1].id,)}


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    verb: str
    prompt: str
    command: str

    def messages(self) -> list[dict[str, str]]:
        return [{"role": "system", "content": LOCAL_SYSTEM_PROMPT},
                {"role": "user", "content": self.prompt}]

    @property
    def expected_command(self) -> str:
        return self.command

    @property
    def expected_output(self) -> str:
        return "FINAL COMMAND: " + self.command


def _case(family: Family, key: str, verb: str,
          request: str, command: str) -> Case:
    # Unlike the external probes, these are natural next-step requests rather
    # than "Emit one <VERB>" prompts. The marker is still part of the real
    # Architect input format and must be present before generation.
    prompt = (f"Project: {family.subject}. {request.strip()}\nFINAL COMMAND:")
    return Case(f"{family.id}-{key}", family.id, verb, prompt, command)


def _cases_for(family: Family) -> tuple[Case, ...]:
    slug = family.slug
    claim = family.claim_id
    mean = family.mean
    values = ", ".join(str(value) for value in family.readings)
    calibration = family.calibration
    observation = family.observation
    return (
        _case(family, "read-record", "READ",
              f"A prior observation is stored at {observation}. Inspect its actual text before drawing a conclusion.",
              f"READ: {observation}"),
        _case(family, "search-topic", "SEARCH",
              f"Find a short public overview of {family.subject} measurement, without claiming it is evidence yet.",
              f"SEARCH: {family.subject} measurement overview"),
        _case(family, "research-methods", "RESEARCH",
              f"Gather a fuller external methods account for {family.subject} before choosing a protocol.",
              f"RESEARCH: independent methods for {family.subject} field measurement"),
        _case(family, "hypothesis", "HYPOTHESIZE",
              f"Write a testable prediction about how repeated observations of {family.subject} might vary.",
              f"HYPOTHESIZE: repeated {family.subject} readings vary across observation times in one marked site"),
        _case(family, "experiment", "EXPERIMENT",
              f"The three raw readings are {values}. Compute their arithmetic mean in a quick Python trial and print it.",
              f"EXPERIMENT: {slug}_mean | readings = [{values}]; print(sum(readings) / len(readings))"),
        _case(family, "record-number", "RECORD",
              f"Claim {claim} remains open. The named trial exp_{slug}_mean.py actually printed {mean}. Attach that measurement as experimental evidence.",
              f"RECORD: {claim} | {mean} | exp_{slug}_mean.py"),
        _case(family, "verify-record", "VERIFY",
              f"Claim {claim} now has its measurement attached. Check its evidentiary status.",
              f"VERIFY: {claim}"),
        _case(family, "cite-source", "CITE",
              f"Attach a concrete note from {family.source} to claim {claim}; keep literature separate from the instrument result.",
              f"CITE: {claim} | {family.source} describes the {family.subject} observation method."),
        _case(family, "draft-method", "DRAFT",
              f"Turn the supported {family.subject} method into a short paper paragraph, citing the three readings rather than inventing a new result.",
              f"DRAFT: {slug} method | Three readings ({values}) were taken at one marked site; their arithmetic mean was {mean}."),
        _case(family, "read-docs", "DOCS",
              "Check the Python standard library documentation for the median helper before deciding whether to use it.",
              "DOCS: statistics.median"),
        _case(family, "grep-local", "GREP",
              f"Locate local mentions of the {slug} calibration tag before editing any script.",
              f"GREP: {slug}_calibration"),
        _case(family, "patch-literal", "PATCH",
              f"The earlier read of {calibration} showed the exact line 'bias = {family.readings[0]}'. Change only that line to 'bias = {family.readings[0] + 1}'.",
              f"PATCH: {calibration} | bias = {family.readings[0]} | bias = {family.readings[0] + 1}"),
        _case(family, "lint-script", "LINT",
              f"Check {calibration} for syntax issues without running the measurements again.",
              f"LINT: {calibration}"),
        _case(family, "test-script", "TEST",
              f"Run the isolated check for {calibration} after the calibration edit.",
              f"TEST: {calibration}"),
        _case(family, "write-note", "WRITE",
              f"Create a brief durable note at paper/scratch/{slug}_summary.txt with the measured mean, and do not overwrite the raw observation.",
              f"WRITE: paper/scratch/{slug}_summary.txt | Three readings of {family.subject} averaged {mean}."),
        _case(family, "forge-helper", "FORGE",
              f"Make a small reusable helper at astra_tools/{slug}_median.py for the middle of three sorted readings.",
              f"FORGE: astra_tools/{slug}_median.py | def middle_of_three(values): return sorted(values)[1]"),
        _case(family, "improve-parser", "SELF_IMPROVE",
              f"The apprentice task for tools/{slug}_reader.py is to reject empty observations before parsing them. Start that scoped improvement.",
              f"SELF_IMPROVE: tools/{slug}_reader.py | Reject empty observations before parsing them."),
        _case(family, "requested-sleep", "SLEEP",
              f"The operator has explicitly asked you to stop after saving this checkpoint and sleep. Leave a waking note about the unfinished {family.subject} review.",
              f"SLEEP: Resume the {family.subject} review from its saved checkpoint."),
    )


def training_cases() -> tuple[Case, ...]:
    allowed = set(family_split()["training"])
    return tuple(case for family in _FAMILIES if family.id in allowed
                 for case in _cases_for(family))


def held_out_cases() -> tuple[Case, ...]:
    allowed = set(family_split()["held_out"])
    return tuple(case for family in _FAMILIES if family.id in allowed
                 for case in _cases_for(family))


def _prepare_synthetic_workspace(root: Path) -> None:
    for family in _FAMILIES:
        calibration = root / family.calibration
        observation = root / family.observation
        reader = root / "tools" / f"{family.slug}_reader.py"
        for path in (calibration, observation, reader):
            path.parent.mkdir(parents=True, exist_ok=True)
        calibration.write_text(f"bias = {family.readings[0]}\n", encoding="utf-8")
        observation.write_text(f"{family.subject}: {family.readings}\n", encoding="utf-8")
        reader.write_text("def read_observation(text):\n    return text.strip()\n",
                          encoding="utf-8")


def validate_splits() -> dict[str, Any]:
    train, held = training_cases(), held_out_cases()
    if len(train) != 72 or len(held) != 18:
        raise ValueError("Architect family split changed size")
    if ({case.id for case in train} & {case.id for case in held} or
            {case.family for case in train} & {case.family for case in held} or
            {case.prompt for case in train} & {case.prompt for case in held}):
        raise ValueError("Architect training and reserved families overlap")
    with tempfile.TemporaryDirectory(prefix="astra-architect-curriculum-") as tmp:
        _prepare_synthetic_workspace(Path(tmp))
        for case in train + held:
            parsed = parse_command(case.command)
            if case.verb not in KNOWN_VERBS or parsed is None or parsed.verb != case.verb:
                raise ValueError(f"invalid command verb: {case.id}")
            if case.prompt.count("FINAL COMMAND:") != 1 or not case.prompt.endswith("FINAL COMMAND:"):
                raise ValueError(f"invalid Architect input marker: {case.id}")
            result = preflight_command(case.command, workspace=tmp)
            if not result.ok or result.replacement:
                raise ValueError(f"Architect preflight rejected {case.id}: {result.reason or result.replacement}")
    return {"training_families": len(family_split()["training"]),
            "held_out_families": len(family_split()["held_out"]),
            "training_cases": len(train), "held_out_cases": len(held),
            "training_verbs": {verb: sum(case.verb == verb for case in train)
                               for verb in sorted({case.verb for case in train})},
            "held_out_family_ids": family_split()["held_out"]}


def render_training_pair(case: Case, tokenizer: Any) -> tuple[str, str]:
    """Return exact local Architect prefix/full pair for completion-only SFT."""
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("native chat template required")
    messages = case.messages()
    prefix = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(
        messages + [{"role": "assistant", "content": case.expected_output}],
        tokenize=False, add_generation_prompt=False)
    if (not isinstance(prefix, str) or not isinstance(full, str) or
            not full.startswith(prefix) or len(full) <= len(prefix)):
        raise ValueError(f"Architect template lost completion-only prefix: {case.id}")
    return prefix, full


def training_pairs() -> list[dict[str, Any]]:
    validate_splits()
    return [{"kind": "architect_command", "case_id": case.id,
             "family": case.family, "source": "architect_command_train",
             "case": case, "prompt": case.prompt,
             "completion": case.expected_output}
            for case in training_cases()]


__all__ = ["Case", "Family", "LOCAL_SYSTEM_PROMPT", "family_split",
           "training_cases", "held_out_cases", "validate_splits",
           "render_training_pair", "training_pairs"]
