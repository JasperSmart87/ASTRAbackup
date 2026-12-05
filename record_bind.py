"""record_bind.py -- why my results stopped becoming evidence, and the two joins that were missing
(Wren for Jasper, 1 Dec 2026; each switch defaults on, "0" = exactly as before).

Found live on 1 Dec 2026: no RECORD of mine had reached evidence_links.jsonl since 10 Nov.
  * My project since 11 Nov ("Fibonacci-Prime Visual Rhythms", origin interest) was minted with no claim,
    and 27 claims are open, so research_loop.project_claim() and paper.single_open_claim() both give None:
    every EXPERIMENT since then ran UNBOUND (no [CLAIM_BIND] line in today's logs).
  * A RECORD as experiment needs the run's receipt bound to that exact claim (match_claim_measurements:
    "run is not bound to this exact claim"), so an unbound run could never be recorded as an experiment,
    even when it printed exactly the numbers I wrote. My five RECORDs on C2 fell back to reasoning, with
    no run id, and note_from_record quarantined them ("missing_id"). Nothing new reached my training.
  * The training join (evidence_link._validate_pair) already binds an unbound receipt to the RECORD's claim
    ("Harvest stores the receipt before RECORD binds a claim. Bind a copy here."); only RECORD refused.

ASTRA_RECORD_LATE_BIND: at RECORD time, a sealed run that was not bound when it ran is bound to the claim I
  name -- only when the run measures what the claim is about (research_loop.quantity_match on the run's own
  script, the same test the automatic binding uses), and every number I wrote must still match the run's
  sealed stdout under the names it printed (match_claim_measurements, unchanged). A run already bound to a
  different claim is still refused.
ASTRA_HYPOTHESIZE_BINDS_PROJECT: HYPOTHESIZE while my active project has no open claim of its own makes the
  new claim the one my project continues, so my next EXPERIMENTs that measure it bind when they run.
ASTRA_RECORD_BARE_RUN_NAME: "RECORD: C2 | ... | body_strain_rows" -- a last field that is only the name of
  an EXPERIMENT I ran -- is looked up exactly like "experiment body_strain_rows" (experiment_receipts
  record_named_run); it is stored as experiment only if that sealed run shows every number as I wrote it.
"""
from __future__ import annotations

import base64
import os
from typing import Any, Dict, Optional, Tuple

LATE_BIND = "ASTRA_RECORD_LATE_BIND"
PROJECT_BIND = "ASTRA_HYPOTHESIZE_BINDS_PROJECT"
BARE_NAME = "ASTRA_RECORD_BARE_RUN_NAME"


def _on(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "false", "no")


def late_bind_on() -> bool:
    return _on(LATE_BIND)


def project_bind_on() -> bool:
    return _on(PROJECT_BIND)


def bare_name_on() -> bool:
    return _on(BARE_NAME)


def run_name(receipt: Dict[str, Any]) -> str:
    base = str((receipt.get("source") or {}).get("path") or "").replace("\\", "/").rsplit("/", 1)[-1]
    if base.lower().endswith(".py"):
        base = base[:-3]
    return base[4:] if base.startswith("exp_") else base


def late_bind(receipt: Dict[str, Any], claim: Dict[str, Any]) -> Dict[str, Any]:
    """A validated receipt, bound to `claim` if it was unbound and measures what the claim states.
    Raises experiment_receipts.ReceiptError with her-readable reasons otherwise (bound runs pass through)."""
    from experiment_receipts import ReceiptError, bind_execution_receipt  # noqa: PLC0415
    if not late_bind_on() or receipt.get("claim_binding") is not None or not claim:
        return receipt
    import research_loop as rl  # noqa: PLC0415
    try:
        src = base64.b64decode(receipt["source"]["content_b64"]).decode("utf-8", errors="replace")
    except (KeyError, TypeError, ValueError) as e:
        raise ReceiptError("run %s: its sealed source is unreadable (%s)" % (str(receipt.get("run_id"))[:8], e))
    # ASTRA_SUBJECT_MATCH (Wren, 1 Dec 2026): the run must also work on what the claim is about (run_matches_claim
    # = quantity_match + subject_match; with the switch at 0 it is quantity_match exactly as before).
    ok, why = rl.run_matches_claim(str(claim.get("text") or ""), run_name(receipt), src)
    if not ok:
        raise ReceiptError("run %s was not bound to %s when it ran and cannot be bound now: %s"
                           % (str(receipt.get("run_id"))[:8], claim.get("id"), why))
    return bind_execution_receipt(receipt, str(claim["id"]), str(claim["text"]))


def adopt_claim(state: Any, paper: Any, cid: str) -> str:
    """HYPOTHESIZE -> my active project continues this claim when it has no open claim of its own.
    Returns the line to add to the HYPOTHESIZE reply ('' when nothing changed)."""
    if not project_bind_on() or state is None:
        return ""
    import research_loop as rl  # noqa: PLC0415
    project = state.load_project() or {}
    if not project.get("active") or str(project.get("title") or "None") == "None":
        return ""
    if rl.project_claim(paper, project) is not None:
        return ""
    c = paper.get_claim(cid)
    if c is None or str(c.get("id")) != str(cid):
        return ""
    state.save_project(claim_id=str(cid), claim_sha256=rl.claim_sha(c.get("text")))
    return ("\nMY PROJECT now continues %s (it had no open claim of its own), so my next EXPERIMENT that "
            "measures what %s states is bound to it when it runs, and RECORD can use its numbers." % (cid, cid))


def bare_run_name(fields) -> Optional[Tuple[str, str]]:
    """(result, run name) when the RECORD's last field is only a run name; else None (caller checks the runs)."""
    import re  # noqa: PLC0415
    if not bare_name_on() or len(fields) < 3:
        return None
    last = str(fields[-1]).strip().strip("`'\"").strip()
    kinds = {"experiment", "reasoning", "literature"}
    if not last or last.lower() in kinds or (len(fields) >= 4 and fields[-2].strip().lower() in kinds):
        return None
    if re.match(r"(?i)(experiment|reasoning|literature)\b", last):
        return None
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,79}(?:@[A-Za-z]?\d+)?", last) or last.lower().endswith((".py", ".json")):
        return None
    return "|".join(fields[1:-1]).strip(), last.split("@", 1)[0]
