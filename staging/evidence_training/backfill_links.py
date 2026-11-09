"""Build an evidence-link file from exact joins. It does not rewrite its inputs.

Reads a corpus jsonl, ``paper/claims.json``, and ``paper/artifacts/runs/<run_id>.json``.
Writes only a new links jsonl. A run is joined only when one claim matches by
``claim_id`` and ``claim_sha256``, or when that run id appears on exactly one
claim's evidence and that evidence carries the same claim hash. Measurement
values must be equal. Nothing is inferred.

``timeline.ZEROED_RUNS`` was not in the handoff. Pass ``--zeroed-runs`` or have
the live ``timeline`` module importable. Without that set the tool refuses,
including in dry-run, so a zeroed run cannot be counted as accepted.

Rows with no judge verdict are ``train_as=measurement``. They train the
measurement record, not a supported or refuted outcome.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import evidence_link

PROVENANCE = "backfill"


class BackfillError(RuntimeError):
    """An exact join cannot be made safely."""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[Any]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_zeroed_runs(path: str | None) -> set[str]:
    if path:
        data = _read_json(Path(path))
        values = data.get("run_id") if isinstance(data, dict) else data
        if not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values):
            raise BackfillError("--zeroed-runs must be a JSON list of run ids, or {\"run_id\": [...]}")
        return set(values)
    try:
        import timeline
    except Exception as exc:
        raise BackfillError(
            "timeline.ZEROED_RUNS was not in the handoff and --zeroed-runs was not given "
            f"({type(exc).__name__})"
        ) from exc
    runs = getattr(timeline, "ZEROED_RUNS", None)
    if not isinstance(runs, (set, list, tuple)) or not runs or any(not isinstance(item, str) for item in runs):
        raise BackfillError("timeline.ZEROED_RUNS is missing or empty; refusing to backfill")
    return {str(item) for item in runs}


def _claims(path: Path) -> list[dict[str, Any]]:
    data = _read_json(path)
    rows = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise BackfillError("claims.json has no claims list")
    return [row for row in rows if isinstance(row, dict)]


def _evidence_hits(claims: list[dict[str, Any]], run_id: str) -> list[tuple[dict[str, Any], str | None]]:
    hits = []
    for claim in claims:
        evidence = claim.get("evidence")
        if not isinstance(evidence, list):
            continue
        for row in evidence:
            if not isinstance(row, dict):
                continue
            prov = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
            receipt = prov.get("execution_receipt") if isinstance(prov.get("execution_receipt"), dict) else {}
            named = prov.get("run_id") or receipt.get("run_id")
            if named != run_id:
                continue
            sha = prov.get("claim_sha256")
            hits.append((claim, sha if isinstance(sha, str) else None))
    return hits


def _verb(command: str) -> str:
    head = command.strip().split(":", 1)[0].split("|", 1)[0].strip().upper()
    return head


def _result_text(measurements: dict[str, Any]) -> str:
    return "\n".join(f"{name}={measurements[name]}" for name in sorted(measurements))


def _same_measurements(left: Any, right: Any) -> bool:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _link(arc: dict[str, Any], claim: dict[str, Any], measurements: dict[str, Any], run_id: str) -> dict[str, Any]:
    claim_text = str(claim.get("text") or "")
    judged = evidence_link._judge_label(claim_text, measurements)
    train_as = "judged" if judged in ("supported", "refuted") else "measurement"
    link = {
        "type": "evidence_link",
        "provenance": PROVENANCE,
        "train_as": train_as,
        "run_id": run_id,
        "claim_id": claim.get("id"),
        "claim_text": claim_text,
        "artifact_ref": f"paper/artifacts/runs/{run_id}.json",
        "result": _result_text(measurements),
        "measurements": measurements,
        "units": {},
        "kind": "numeric",
        "caller_verdict": judged,
        "observation": "",
        "context_sha256": "",
        "judge_source": "research_loop.judge",
        "ground_truth": False,
    }
    link["link_id"] = evidence_link._link_id(link)
    link["corpus_arc_id"] = arc.get("arc_id")
    return link


def plan(
    corpus_path: str,
    claims_path: str,
    runs_dir: str,
    *,
    denylist_path: str | None = None,
    zeroed_path: str | None = None,
) -> dict[str, Any]:
    """Count exact joins. Does not write."""
    try:
        zeroed = load_zeroed_runs(zeroed_path)
    except BackfillError as exc:
        return {"refused": True, "writes": False, "reason": str(exc), "accepted": 0, "links": []}
    corpus = Path(corpus_path)
    claims_file = Path(claims_path)
    runs = Path(runs_dir)
    denylist = evidence_link._load_denylist(denylist_path)
    rows = _read_jsonl(corpus)
    claims = _claims(claims_file)
    by_id: dict[str, list[dict[str, Any]]] = {}
    for claim in claims:
        claim_id = claim.get("id")
        if isinstance(claim_id, str) and claim_id:
            by_id.setdefault(claim_id, []).append(claim)
    by_run: dict[str, list[dict[str, Any]]] = {}
    missing_id = 0
    for row in rows:
        if not isinstance(row, dict):
            missing_id += 1
            continue
        prov = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        run_id = prov.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            missing_id += 1
            continue
        by_run.setdefault(run_id, []).append(row)
    reasons: dict[str, int] = {}
    if missing_id:
        reasons["missing_id"] = missing_id
    links: list[dict[str, Any]] = []

    def skip(reason: str) -> None:
        reasons[reason] = reasons.get(reason, 0) + 1

    for run_id, arcs in by_run.items():
        if len(arcs) != 1:
            skip("ambiguous_join")
            continue
        arc = arcs[0]
        if run_id in zeroed:
            skip("zeroed_run")
            continue
        if run_id in denylist["run_id"] or run_id in denylist["heldout_run_id"]:
            skip("denylist" if run_id in denylist["run_id"] else "heldout")
            continue
        command = str(arc.get("final_command") or "")
        if _verb(command) != "EXPERIMENT":
            skip("not_experiment")
            continue
        prov = arc["provenance"]
        receipt = prov.get("receipt") if isinstance(prov.get("receipt"), dict) else None
        if receipt is None:
            skip("missing_receipt")
            continue
        measurements = receipt.get("measurements")
        if not isinstance(measurements, dict) or not measurements:
            skip("no_measurements")
            continue
        artifact_path = runs / f"{run_id}.json"
        if not artifact_path.is_file():
            skip("missing_artifact")
            continue
        artifact = _read_json(artifact_path)
        artifact_receipt = artifact.get("execution_receipt") if isinstance(artifact, dict) else None
        if not isinstance(artifact_receipt, dict):
            skip("missing_artifact")
            continue
        if artifact_receipt.get("run_id") != run_id or not _same_measurements(
            artifact_receipt.get("measurements"), measurements,
        ):
            skip("wrong_value")
            continue
        binding = receipt.get("claim_binding") if isinstance(receipt.get("claim_binding"), dict) else None
        claim: dict[str, Any] | None = None
        if binding is not None:
            claim_id = binding.get("claim_id")
            claim_sha = binding.get("claim_sha256")
            found = by_id.get(claim_id) if isinstance(claim_id, str) else None
            if not found or len(found) != 1 or not isinstance(claim_sha, str):
                skip("no_binding")
                continue
            if _sha(str(found[0].get("text") or "")) != claim_sha:
                skip("wrong_claim")
                continue
            claim = found[0]
        else:
            hits = _evidence_hits(claims, run_id)
            claim_ids = {str(item.get("id") or "") for item, _sha_value in hits}
            if len(claim_ids) != 1 or "" in claim_ids:
                skip("ambiguous_join" if len(claim_ids) > 1 else "no_binding")
                continue
            claim, evidence_sha = hits[0]
            if not evidence_sha or evidence_sha != _sha(str(claim.get("text") or "")):
                skip("no_binding")
                continue
            if any(sha != evidence_sha for _item, sha in hits):
                skip("ambiguous_join")
                continue
        assert claim is not None
        claim_id = str(claim.get("id") or "")
        if (claim_id, run_id) in denylist["claim_run"] or (claim_id, run_id) in denylist["heldout_claim_run"]:
            skip("heldout" if (claim_id, run_id) in denylist["heldout_claim_run"] else "denylist")
            continue
        links.append(_link(arc, claim, measurements, run_id))
    judged = sum(1 for link in links if link["train_as"] == "judged")
    return {
        "refused": False,
        "writes": False,
        "accepted": len(links),
        "measurement_records": len(links) - judged,
        "judged_records": judged,
        "reasons": reasons,
        "links": links,
        "zeroed_runs": len(zeroed),
    }


def _refuse_output(out: Path, inputs: list[Path]) -> None:
    if out.exists():
        raise BackfillError(f"refusing to overwrite {out}")
    resolved = out.resolve()
    for source in inputs:
        if source.exists() and resolved == source.resolve():
            raise BackfillError(f"refusing to write over input {source}")
        if source.is_dir() and source.resolve() in resolved.parents:
            raise BackfillError(f"refusing to write inside input directory {source}")


def write_links(summary: dict[str, Any], out: str, inputs: list[str]) -> None:
    if summary.get("refused"):
        raise BackfillError(str(summary.get("reason") or "backfill refused"))
    destination = Path(out)
    _refuse_output(destination, [Path(path) for path in inputs])
    text = "".join(json.dumps(link, ensure_ascii=False, sort_keys=True) + "\n" for link in summary["links"])
    destination.write_text(text, encoding="utf-8")


def main(argv: list[str]) -> int:
    corpus = claims = runs = out = zeroed = denylist = ""
    dry = False
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--dry-run":
            dry = True
            index += 1
            continue
        if item in {"--corpus", "--claims", "--runs", "--out", "--zeroed-runs", "--denylist"} and index + 1 < len(argv):
            value = argv[index + 1]
            if item == "--corpus":
                corpus = value
            elif item == "--claims":
                claims = value
            elif item == "--runs":
                runs = value
            elif item == "--out":
                out = value
            elif item == "--zeroed-runs":
                zeroed = value
            else:
                denylist = value
            index += 2
            continue
        raise BackfillError(
            "usage: backfill_links.py --corpus PATH --claims PATH --runs DIR "
            "[--denylist PATH] [--zeroed-runs PATH] [--dry-run | --out PATH]"
        )
    if not corpus or not claims or not runs or (not dry and not out):
        raise BackfillError("backfill needs --corpus, --claims, --runs, and either --dry-run or --out")
    summary = plan(
        corpus, claims, runs,
        denylist_path=denylist or None,
        zeroed_path=zeroed or None,
    )
    public = {key: value for key, value in summary.items() if key != "links"}
    public["writes"] = False
    if not dry and not summary.get("refused"):
        write_links(summary, out, [corpus, claims, runs])
        public["writes"] = True
        public["out"] = out
    json.dump(public, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 2 if summary.get("refused") else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except BackfillError as exc:
        sys.stderr.write(str(exc) + "\n")
        raise SystemExit(2) from exc
