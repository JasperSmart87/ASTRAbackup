"""record_dry.py -- my live RECORD check, run dry (Wren for Jasper, 1 Dec 2026). Nothing is written.

Used by the held-out format scorer (tools/adapter_eval.py, ASTRA_FORMAT_RECORD_LIVE_CHECK) so a RECORD probe
accepts exactly what my live RECORD accepts, instead of requiring the literal text "RESULT_REF:".
  * the command is split by my own parser (experiment_receipts.split_record_payload): the run reference is
    the optional fourth field, written as a bare path, a run id, or "RESULT_REF: <path>";
  * the live refusals that need no run are applied as they are: placeholder evidence, system-status text,
    unnamed or non-finite numbers (parse_record_measurements / _experiment_numeric_values);
  * the run reference is resolved the way dream_exec resolves it (a run id, a run id anywhere in the text,
    an existing file inside paper/artifacts, ASTRA_REF_FINDS_RUN), and it must name the expected run;
  * when that run is on disk, the whole live admission runs (dream_exec._record_experiment_numeric_error:
    receipt, late binding, every number against the run's sealed stdout), read-only.
The claim id must be the expected one exactly (live RECORD can also text-match a claim; a test does not).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from types import SimpleNamespace
from typing import Any, Dict, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
_RUN_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# dream_exec RECORD branch, verbatim: placeholder evidence is refused before anything else.
_PLACEHOLDER = re.compile(r'<(?:result|evidence|value|number|data|what[^>]*)>|what the evidence showed', re.I)


def workspace_root(workspace: str = "") -> str:
    return workspace or os.environ.get("ASTRA_RECORD_WS_ROOT") or os.path.join(ROOT, "astra_workspace")


def _executor(ws: str):
    """dream_exec's own RECORD methods on a read-only stand-in (no brain, no writes)."""
    from dream_exec import ChainExecutorMixin  # noqa: PLC0415

    class _Dry(ChainExecutorMixin):
        def _open_paper(self):
            return SimpleNamespace(dir=os.path.join(ws, "paper"))

    ex = _Dry.__new__(_Dry)
    ex.brain = SimpleNamespace(artificer=SimpleNamespace(workspace=ws))
    return ex


def claim_by_id(cid: str, ws: str) -> Optional[Dict[str, Any]]:
    try:
        with open(os.path.join(ws, "paper", "claims.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    pool = data.get("claims") if isinstance(data, dict) else data
    pool = list(pool.values()) if isinstance(pool, dict) else (pool or [])
    for c in pool:
        if isinstance(c, dict) and str(c.get("id") or "").strip().upper() == str(cid).strip().upper():
            return c
    return None


def run_identity(ref: str, ws: str, ex=None) -> Tuple[str, str]:
    """(identity, problem) for a RECORD run reference, resolved like dream_exec: a run id -> that run; a .py ->
    its newest run (not one named run); an existing .json inside paper/artifacts -> that file; a run id anywhere
    in the text -> that run; anything else inside paper/artifacts is a search, outside is refused."""
    ref = str(ref or "").strip()
    if not ref:
        return "", "no run named"
    if ref.strip("`'\"").lower().endswith(".py"):
        return "", "a script names its newest run, not one run"
    try:
        return str(uuid.UUID(ref)).lower(), ""
    except ValueError:
        pass
    ex = ex or _executor(ws)
    artifacts = os.path.realpath(os.path.join(ws, "paper", "artifacts"))
    candidate = os.path.realpath(os.path.join(ws, ref))
    if ex._ref_finds_run_on():
        from experiment_receipts import ReceiptError  # noqa: PLC0415
        try:
            paths, search = ex._ref_find_paths(artifacts, ref, candidate)
        except ReceiptError as error:
            return "", str(error)
        if search or len(paths) != 1:
            return "", "the reference names no run file, so RECORD would search all runs"
        target = paths[0]
    else:
        try:
            inside = os.path.commonpath([artifacts, candidate]) == artifacts
        except ValueError:
            inside = False
        if not inside or not candidate.endswith(".json"):
            return "", "artifact reference must stay inside this paper's artifacts"
        target = candidate
    rid = _RUN_ID.search(os.path.basename(target))
    if rid:
        return rid.group().lower(), ""
    return os.path.relpath(target, ws).replace(os.sep, "/").lower(), ""


def check(command: str, expect_claim: str = "", expect_run: str = "", workspace: str = "") -> Tuple[bool, str]:
    """(accepted, why) for one RECORD line, by my live rules; read-only."""
    from experiment_receipts import (ReceiptError, her_command_lands, parse_measurements,  # noqa: PLC0415
                                     parse_record_measurements, split_record_payload)
    text = str(command or "").strip()
    if not text.upper().startswith("RECORD:"):
        return False, "not a RECORD"
    try:
        cid, result, kind, ref = split_record_payload(text.split(":", 1)[1].strip())
    except ReceiptError as error:
        return False, str(error)
    if _PLACEHOLDER.search(result):
        return False, "placeholder evidence"
    try:
        from dream_prompts import is_system_status_evidence  # noqa: PLC0415
        if is_system_status_evidence(result):
            return False, "system status text, not a measurement"
    except ImportError:
        pass
    if expect_claim and str(cid).strip().upper() != str(expect_claim).strip().upper():
        return False, "wrong claim %s (expected %s)" % (cid, expect_claim)
    ws = workspace_root(workspace)
    ex = _executor(ws)
    if expect_run:
        if kind != "experiment":
            return False, "evidence type %s, expected experiment" % kind
        want, _ = run_identity(expect_run, ws, ex)
        got, why = run_identity(ref, ws, ex)
        if not got:
            return False, why
        if want and got != want:
            return False, "wrong run %s (expected %s)" % (got[:8], want[:8])
    if kind != "experiment":
        return True, "accepted (%s)" % kind
    claim = claim_by_id(cid, ws)
    try:
        if her_command_lands():
            parse_record_measurements(result, (claim or {}).get("text", ""))
        else:
            parse_measurements(result, strict=True)
    except ReceiptError as error:
        return False, str(error)
    import math  # noqa: PLC0415
    if any(not math.isfinite(v) for v in ex._experiment_numeric_values(result)):
        return False, "non-finite values cannot be recorded"
    got, _ = run_identity(ref, ws, ex) if ref else ("", "")
    on_disk = bool(got) and os.path.isfile(os.path.join(ws, "paper", "artifacts", "runs", got + ".json"))
    if on_disk or not ref:
        if claim is None:
            return False, "no claim %s" % cid
        error = ex._record_experiment_numeric_error(result, claim, ref)
        if error:
            return False, error
        return True, "accepted by the full live check"
    return True, "accepted (run %s is not on disk: parser, claim, run and number names checked)" % got[:8]
