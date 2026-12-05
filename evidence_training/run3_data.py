"""Run-3 training rows. Used only when ``ASTRA_EVIDENCE_TRAIN`` is exactly ``1``.

The header (claim, run, result reference, measurement, target) is prompt context.
The supervised text is one command line. RECORD rows use Jasper's four-field
form. Near-duplicate commands are dropped, C29 is capped, and a pre-collected
incumbent jsonl can fill the 20–30% replay band. This module does not train,
does not move the watermark, and does not start a GPU.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

SWITCH = "ASTRA_EVIDENCE_TRAIN"
STATE_SPLIT_ENV = "ASTRA_RECORD_STATE_SPLIT"   # default on; "0" = old behaviour (one input, two targets)
REPLAY_ENV = "ASTRA_EVIDENCE_REPLAY"
INCUMBENT_ID = "approved20261031-102324"
LEGAL_VERBS = ("EXPERIMENT", "FORGE", "PATCH", "RECORD")
SKILL_VERBS = ("EXPERIMENT", "FORGE", "PATCH")

_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_NAME = re.compile(r"\b(?:curio|debug|verify|exp)_[A-Za-z0-9_]*")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_UNIT = re.compile(r"\s+unit=\S+")
_ROOT = Path(__file__).resolve().parent


class Run3Error(RuntimeError):
    """The rebuilt set would not be the run-3 mix, so it is not frozen."""


def state_split_on() -> bool:
    return os.environ.get(STATE_SPLIT_ENV, "1").strip().lower() not in ("0", "off", "false", "no")


def evidence_enabled() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def word_id(index: int) -> str:
    chars: list[str] = []
    value = index
    while True:
        chars.append(chr(ord("a") + (value % 26)))
        value //= 26
        if value == 0:
            break
    return "row" + "".join(chars)


def normalise_command(text: str) -> str:
    """UUIDs, experiment-style names, and numbers become placeholders."""
    text = _UUID.sub("<UUID>", text)
    text = _NAME.sub("<NAME>", text)
    return _NUMBER.sub("<N>", text)


def shingles(text: str, width: int = 5) -> set[tuple[str, ...]]:
    tokens = text.split()
    if len(tokens) < width:
        return set()
    return {tuple(tokens[index:index + width]) for index in range(len(tokens) - width + 1)}


def jaccard(left: set[tuple[str, ...]], right: set[tuple[str, ...]]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


# Wren for Jasper, 1 Dec 2026 (gym trials 2-4: held-out EXPERIMENT lines with " | " between statements went 5 -> 21-26
# of 99, the main format loss). 56 of her 223 curated EXPERIMENT commands carry their code on the lines after the
# first, and only the first line (often just the import) was supervised, so training taught a command that stops
# after the import. ASTRA_RUN3_FULL_EXPERIMENT (default on; "0" = old first-line-only): the code lines are joined
# with "; " (comments cut) into the one supervised line ONLY when the joined line parses to exactly the same code (same AST);
# otherwise "" is returned and the row is left out rather than taught cut short.
FULL_EXPERIMENT_ENV = "ASTRA_RUN3_FULL_EXPERIMENT"


def _drop_comments(lines: list[str]) -> list[str]:
    """The lines with their # comments cut (tokenizer positions, so a # inside a string stays)."""
    import io  # noqa: PLC0415
    import tokenize  # noqa: PLC0415
    out = list(lines)
    try:
        for tok in tokenize.generate_tokens(io.StringIO("\n".join(lines) + "\n").readline):
            if tok.type == tokenize.COMMENT:
                row, col = tok.start
                out[row - 1] = out[row - 1][:col].rstrip()
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return list(lines)
    return out


def _whole_experiment(first: str, rest: list[str]) -> str:
    body = [line for line in rest if line.strip()]
    if not body or os.environ.get(FULL_EXPERIMENT_ENV, "1").strip() == "0":
        return first
    if first.split(":", 1)[0].strip().upper() != "EXPERIMENT" or "|" not in first:
        return first
    head, code = first.split("|", 1)
    lines = [code.strip()] + [line.rstrip() for line in body]
    original = "\n".join(lines)
    joined = "; ".join(part.strip() for part in _drop_comments(lines) if part.strip())
    try:
        same = ast.dump(ast.parse(original)) == ast.dump(ast.parse(joined))
    except (SyntaxError, ValueError):
        same = False
    return head.rstrip() + " | " + joined if same else ""


def _command_line(pair: dict[str, Any]) -> str:
    """The first command line, without a ``COMMAND:`` wrapper or a later body."""
    completion = str(pair.get("completion") or "")
    command: list[str] = []
    started = False
    for line in completion.splitlines():
        if line.startswith("COMMAND:"):
            started = True
            rest = line[len("COMMAND:"):].strip()
            if rest:
                command.append(rest)
            continue
        if started:
            command.append(line)
    if command:
        return _whole_experiment(command[0].strip(), command[1:])
    stored = str(pair.get("command_line") or "").strip()
    if stored:
        lines = stored.splitlines()
        return _whole_experiment(lines[0].strip(), lines[1:])
    first = completion.strip().splitlines()[0].strip() if completion.strip() else ""
    verb = first.split(":", 1)[0].strip().upper()
    if verb in LEGAL_VERBS and ":" in first:
        return first
    return ""


def _header_block(pair: dict[str, Any]) -> str:
    if str(pair.get("evidence_header") or "").strip():
        return str(pair["evidence_header"]).strip()
    lines = []
    started = False
    for line in str(pair.get("completion") or "").splitlines():
        if line.startswith("COMMAND:"):
            started = True
            continue
        if not started:
            lines.append(line)
    return "\n".join(lines).strip()


def _markers(pair: dict[str, Any]) -> list[str]:
    markers = pair.get("evidence_markers")
    if not isinstance(markers, list):
        return []
    return [marker for marker in markers if isinstance(marker, str) and marker]


def supervised_texts(pair: dict[str, Any]) -> tuple[str, str]:
    """User text, including the evidence header, and the supervised assistant text.

    Replay rows supervise the incumbent completion. Skill rows supervise one
    ``FINAL COMMAND`` line. Header lines stay in the user text.
    """
    prompt = str(pair.get("prompt") or "").rstrip()
    if pair.get("kind") == "replay":
        return prompt, str(pair.get("completion") or "")
    if pair.get("state") == "pre_measurement":   # ASTRA_RECORD_STATE_SPLIT: the turn before any measurement is open
        command = _command_line(pair)
        return prompt, ("FINAL COMMAND: " + command) if command else ""
    header = _header_block(pair)
    user = prompt
    if header and header not in user:
        user = (user + "\n" + header).strip()
    missing = [marker for marker in _markers(pair) if marker not in user]
    if missing:
        user = (user + "\n" + "\n".join(missing)).strip()
    command = _command_line(pair)
    if not command:
        return user, ""
    return user, "FINAL COMMAND: " + command


def _measurement_text(pair: dict[str, Any]) -> str:
    parts: list[str] = []
    for marker in _markers(pair):
        if not marker.startswith("MEASUREMENT:"):
            continue
        body = _UNIT.sub("", marker[len("MEASUREMENT:"):].strip())
        if body:
            parts.append(body)
    return " ".join(parts)


def _artifact_path(pair: dict[str, Any]) -> str:
    for marker in _markers(pair):
        if marker.startswith("RESULT_REF:"):
            path = marker[len("RESULT_REF:"):].strip()
            if path.startswith("paper/artifacts/runs/") and path.endswith(".json"):
                return path
    run_id = str(pair.get("run_id") or "").strip()
    return f"paper/artifacts/runs/{run_id}.json"


def record_line(pair: dict[str, Any]) -> str:
    """Jasper's four-field RECORD. The no-pipe form is not produced here."""
    claim = str(pair.get("claim_id") or "").strip()
    measurements = _measurement_text(pair)
    path = _artifact_path(pair)
    if not claim or not measurements or "|" in measurements or "|" in claim:
        raise Run3Error(f"RECORD fields are incomplete for {claim or pair.get('run_id')}")
    return f"RECORD: {claim} | {measurements} | experiment | RESULT_REF: {path}"


def _mirror_prompt(prompt: str) -> bool:
    return "[MIRROR" in prompt.upper()


def _skill_rows(pairs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    kept: list[dict[str, Any]] = []
    dropped_mirror = 0
    for pair in pairs:
        if _mirror_prompt(str(pair.get("prompt") or "")):
            dropped_mirror += 1
            continue
        command = _command_line(pair)
        verb = command.split(":", 1)[0].strip().upper()
        if verb not in SKILL_VERBS:
            continue
        row = dict(pair)
        row["command_line"] = command
        row["evidence_header"] = _header_block(pair)
        row["kind"] = verb.lower()
        kept.append(row)
    return kept, dropped_mirror


def dedupe_commands(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Drop a later row whose normalised command matches, or whose 5-shingle Jaccard is at least 0.8."""
    kept: list[dict[str, Any]] = []
    norms: list[str] = []
    bags: list[set[tuple[str, ...]]] = []
    dropped = 0
    for row in rows:
        command = str(row.get("command_line") or _command_line(row))
        norm = normalise_command(command)
        bag = shingles(norm)
        if any(norm == earlier for earlier in norms) or any(jaccard(bag, earlier) >= 0.8 for earlier in bags):
            dropped += 1
            continue
        kept.append(row)
        norms.append(norm)
        bags.append(bag)
    return kept, dropped


def _claim(row: dict[str, Any]) -> str:
    return str(row.get("claim_id") or "")


def histogram(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(_claim(row) for row in rows if _claim(row))
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def c29_keep_count(rows: list[dict[str, Any]]) -> int:
    """The smaller of the 40% skill-share and three times the next claim."""
    counts = Counter(_claim(row) for row in rows)
    others = {claim: count for claim, count in counts.items() if claim != "C29"}
    other_total = sum(others.values())
    next_largest = max(others.values()) if others else 0
    cap = 3 * next_largest
    allowed = 0
    for count in range(counts.get("C29", 0) + 1):
        total = other_total + count
        if total == 0:
            continue
        if count / total <= 0.40 + 1e-12 and count <= cap:
            allowed = count
    return allowed


def cap_c29(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep other claims. Keep C29 rows with distinct measurements first."""
    limit = c29_keep_count(rows)
    preferred: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if _claim(row) != "C29":
            continue
        signature = _measurement_text(row)
        if signature not in seen:
            seen.add(signature)
            preferred.append(row)
        else:
            rest.append(row)
    chosen = {id(row) for row in (preferred + rest)[:limit]}
    return [row for row in rows if _claim(row) != "C29" or id(row) in chosen]


def _record_row(pair: dict[str, Any]) -> dict[str, Any]:
    line = record_line(pair)
    row = dict(pair)
    row["kind"] = "record"
    row["command_line"] = line
    row["completion"] = line
    return row


def dedupe_records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    kept: list[dict[str, Any]] = []
    for row in rows:
        key = (_claim(row), _measurement_text(row), _artifact_path(row))
        if key in seen:
            continue
        seen.add(key)
        kept.append(row)
    return kept


def split_record_states(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One input, one target. A RECORD row and an EXPERIMENT/FORGE/PATCH row built from the same turn share their whole
    supervised user text (turn + evidence header), so the weights were told to answer it both ways (trial 6: 11 of 18
    distinct inputs, 55 of 83 rows). The header (CLAIM/RUN/RESULT_REF/MEASUREMENT/TARGET) is what marks an open
    measurement, so it stays on the RECORD row; the skill row is re-keyed to the same turn BEFORE that measurement
    (header removed, markers cleared, state='pre_measurement'), which is also what the held-out format probes look like.
    Rows are never dropped and no completion changes."""
    users: dict[str, set[str]] = {}
    for row in rows:
        if row.get("kind") == "replay":
            continue
        users.setdefault(supervised_texts(row)[0], set()).add("record" if row.get("kind") == "record" else "skill")
    clash = {u for u, kinds in users.items() if len(kinds) > 1}
    if not clash:
        return rows
    out = []
    for row in rows:
        if row.get("kind") not in ("replay", "record") and supervised_texts(row)[0] in clash:
            row = dict(row, state="pre_measurement", evidence_header="", evidence_markers=[])
        out.append(row)
    return out


def _finish_skill_row(row: dict[str, Any]) -> dict[str, Any]:
    done = dict(row)
    command = str(done.get("command_line") or _command_line(done))
    done["command_line"] = command
    done["completion"] = command
    done["evidence_header"] = _header_block(done)
    return done


def _load_replay(path: str) -> list[dict[str, Any]]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        completion = str(row.get("completion") or "")
        digest = str(row.get("sha") or "")
        if hashlib.sha256(completion.encode("utf-8")).hexdigest() != digest:
            raise Run3Error("replay completion sha does not match")
        if str(row.get("incumbent_id") or "") != INCUMBENT_ID:
            raise Run3Error("replay row is not the incumbent")
        prompt = str(row.get("prompt") or "").strip()
        if not prompt or not completion:
            raise Run3Error("replay row is missing a prompt or completion")
        rows.append({
            "prompt": prompt,
            "completion": completion,
            "kind": "replay",
            "incumbent_id": INCUMBENT_ID,
            "sha": digest,
        })
    return rows


def _probe_prompts(paths: list[Path]) -> set[str]:
    found: set[str] = set()
    for path in paths:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            prompt = str(row.get("prompt") or "").strip()
            if prompt:
                found.add(prompt)
    return found


def _replay_count(skill_count: int, available: int) -> int:
    candidates = []
    for count in range(available + 1):
        total = skill_count + count
        if total <= 0:
            continue
        share = count / total
        if 0.20 - 1e-12 <= share <= 0.30 + 1e-12:
            candidates.append(count)
    if not candidates:
        raise Run3Error(
            f"pre-collected replay cannot fill the 20-30% band for {skill_count} skill rows"
        )
    target = skill_count / 3
    return min(candidates, key=lambda count: (abs(count - target), -count))


def rebuild_report(
    pairs: list[dict[str, Any]],
    *,
    replay_path: str | None = None,
) -> dict[str, Any]:
    """Dedupe, cap, add RECORD rows, then optional incumbent replay.

    ``replay_path`` defaults to ``ASTRA_EVIDENCE_REPLAY``. Unset means the skill
    rows only. A path that cannot land in the 20–30% band is refused.
    """
    before = histogram(pairs)
    skill, dropped_mirror = _skill_rows(pairs)
    deduped, dropped = dedupe_commands(skill)
    after_dedupe = histogram(deduped)
    capped = cap_c29(deduped)
    records = dedupe_records([_record_row(row) for row in capped])
    skill_rows = [_finish_skill_row(row) for row in capped] + records
    skill_rows = cap_c29(skill_rows)
    finished = [_finish_skill_row(row) if row.get("kind") != "record" else row for row in skill_rows]
    if state_split_on():   # ASTRA_RECORD_STATE_SPLIT
        finished = split_record_states(finished)
    path = replay_path if replay_path is not None else os.environ.get(REPLAY_ENV, "")
    replay_rows: list[dict[str, Any]] = []
    if path:
        if not Path(path).is_file():
            raise Run3Error(f"replay jsonl is missing: {path}")
        loaded = _load_replay(path)
        banned = _probe_prompts([
            _ROOT / "probes" / "skill_heldout.jsonl",
            _ROOT / "probes" / "format_heldout_v2.jsonl",
        ])
        loaded = [row for row in loaded if row["prompt"] not in banned]
        count = _replay_count(len(finished), len(loaded))
        replay_rows = loaded[:count]
    rows = finished + replay_rows
    final_skill = [row for row in rows if row.get("kind") != "replay"]
    return {
        "rows": rows,
        "input_rows": len(pairs),
        "dropped_mirror": dropped_mirror,
        "dropped_normalised_duplicates": dropped,
        "after_dedupe": len(deduped),
        "after_c29_cap": len(capped),
        "record_rows": sum(1 for row in final_skill if row.get("kind") == "record"),
        "skill_rows": len(final_skill),
        "replay_rows": len(replay_rows),
        "final_rows": len(rows),
        "replay_fraction": (len(replay_rows) / len(rows)) if rows else 0.0,
        "histogram_before": before,
        "histogram_after_dedupe": after_dedupe,
        "histogram_after": histogram(final_skill),
    }


def rebuild_training_rows(pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What ``curated_pairs`` freezes when the evidence switch is on."""
    if not evidence_enabled():
        return list(pairs)
    return rebuild_report(pairs)["rows"]


def _pair(index: int, claim: str, command: str, prompt: str | None = None) -> dict[str, Any]:
    name = word_id(index)
    run_id = f"run-{name}"
    path = f"paper/artifacts/runs/{run_id}.json"
    prompt = prompt or f"Project step for {claim} {name}."
    measurement = f"box_dim={name}"
    header = "\n".join([
        f"CLAIM: {claim}",
        f"RUN: {run_id}",
        f"RESULT_REF: {path}",
        f"MEASUREMENT: {measurement} unit=unavailable",
        "TARGET: measurement_record",
    ])
    return {
        "prompt": prompt,
        "completion": header + "\nCOMMAND: " + command,
        "kind": "evidence",
        "claim_id": claim,
        "run_id": run_id,
        "ground_truth": "false",
        "evidence_markers": [
            f"CLAIM: {claim}",
            f"RUN: {run_id}",
            f"RESULT_REF: {path}",
            f"MEASUREMENT: {measurement} unit=unavailable",
            "TARGET: measurement_record",
        ],
    }


def report_main(argv: list[str]) -> int:
    """Print the rebuild counts for a pairs jsonl. Does not write or train."""
    pairs_path = ""
    replay = None
    args = list(argv[1:] if argv[:1] == ["report"] else argv)
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--pairs" and index + 1 < len(args):
            pairs_path = args[index + 1]
            index += 2
            continue
        if item == "--replay" and index + 1 < len(args):
            replay = args[index + 1]
            index += 2
            continue
        raise Run3Error("usage: run3_data.py report --pairs PATH [--replay PATH]")
    if not pairs_path:
        raise Run3Error("report needs --pairs")
    rows = [json.loads(line) for line in Path(pairs_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    report = rebuild_report(rows, replay_path=replay)
    report.pop("rows", None)
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(report_main(sys.argv[1:]))


def run2_fixture() -> list[dict[str, Any]]:
    """185 rows with the run-2 duplicate class: 174 are C29, and 59 are later near-duplicates.

    The live frozen file is on jaspie and is not in this checkout. This fixture
    has the same counts the spec describes, so the dedupe and the cap can be
    tested here. It is not her file.
    """
    words = (
        "print the box count of the sierpinski curve after scaling the sample "
        "and recording the dimension value for this claim under a fixed seed "
        "inside a quiet workspace without touching the ledger or the watermark "
        "or the adapter and leaving the server where it is"
    ).split()
    anchor = "EXPERIMENT: anchor | " + " ".join(words)
    rows: list[dict[str, Any]] = []
    claims: list[str] = []
    for claim, count in (("C1", 3), ("C2", 2), ("C10", 2), ("C14", 2), ("C18", 2)):
        claims.extend([claim] * count)
    claims.append("C29")  # the anchor
    claims.extend(["C29"] * 114)  # other unique C29 commands
    shared_prompt = "Project step shared by later unique commands."
    for index, claim in enumerate(claims):
        if index == 11:
            command = anchor
            prompt = shared_prompt
        else:
            name = word_id(index)
            command = f"EXPERIMENT: {name} | print(\"{name} keeps its own command body\")"
            prompt = shared_prompt if 12 <= index < 30 else None
        rows.append(_pair(index, claim, command, prompt))
    for index in range(18):
        rows.append(_pair(200 + index, "C29", anchor))
    for index in range(41):
        rows.append(_pair(300 + index, "C29", anchor + " furthermore"))
    return rows
