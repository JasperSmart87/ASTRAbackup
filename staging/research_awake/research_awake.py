"""An open research request during free time, on the quiet agenda she already has.

research_request imports this module from inside is_open, and this module
reads that request back, so those imports stay inside the functions.
live_gaps is the installed package and is imported only when a measurement
is judged.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable

SWITCH = "ASTRA_RESEARCH_AWAKE"
DEVIATE = "ASTRA_CLAIM_CRITERION_DEVIATE"
RESEARCH_TOOLS = ("web_search", "read_url", "fetch_file", "run_python")

log = logging.getLogger("research_awake")
log.setLevel(logging.INFO)


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def within_free_ttl(state: dict[str, Any], ttl: float) -> bool:
    """Free time already charged, not wall clock. A restart gap was not charged."""
    try:
        charged = float(state.get("free_charged") or 0.0)
    except (TypeError, ValueError):
        charged = 0.0
    return charged <= float(ttl)


def note_free(now: float | None = None) -> dict[str, Any]:
    """One free-time tick. Downtime longer than the watcher gap is not charged."""
    if not on():
        return {"counted": False, "gap": None, "charged": None}
    import research_request

    result = research_request.charge_free(now)
    gap = result.get("gap")
    if result.get("counted"):
        log.info("[RESEARCH-AWAKE] free tick charged %.0fs (total %.0fs)", gap or 0, result.get("charged") or 0)
    elif isinstance(gap, (int, float)) and gap > 120:
        log.info("[RESEARCH-AWAKE] downtime gap %.0fs not charged", gap)
    return result


def open_fact() -> str:
    """Data for the quiet turn. Empty when the switch is off or no request is open."""
    if not on():
        return ""
    import research_request

    if not research_request.is_open():
        return ""
    state = research_request.read()
    try:
        charged = float(state.get("free_charged") or 0.0)
    except (TypeError, ValueError):
        charged = 0.0
    return (
        "open_research_request "
        f"topic={state.get('topic')!r} "
        f"steps_remaining={state.get('remaining')} "
        f"free_charged_s={charged:.0f} "
        f"limit_s={float(research_request.TTL_SEC):.0f} "
        f"by={state.get('by')!r}"
    )


def record_schema() -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "record_measurement",
            "description": "Attach this turn's measurements to one open claim id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "measurements": {"type": "object"},
                    "run_id": {"type": "string"},
                },
                "required": ["claim", "measurements"],
                "additionalProperties": False,
            },
        },
    }


def judge_measurement(claim_text: str, measurements: dict[str, Any]) -> str | None:
    """The dream RECORD judge: her criterion first, then research_loop.judge."""
    claim_text = str(claim_text or "")
    measurements = measurements if isinstance(measurements, dict) else {}
    if os.environ.get(DEVIATE, "0").strip() == "1":
        try:
            import live_gaps

            found = live_gaps.judge_claim(claim_text, measurements)
            if found is not None:
                return found
        except Exception as exc:  # noqa: BLE001
            log.warning("[RESEARCH-AWAKE] criterion judge skipped: %s", exc)
    try:
        import research_loop

        if research_loop.resolve_on():
            return research_loop.judge(claim_text, measurements)
    except Exception as exc:  # noqa: BLE001
        log.warning("[RESEARCH-AWAKE] research_loop judge skipped: %s", exc)
    return None


def finish_verdict(
    paper: Any,
    cid: str,
    claim_text: str,
    verdict: str | None,
    measurements: dict[str, Any],
    run_id: str,
    *,
    project: Any = None,
    save_project: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """VERIFY tick, then the same claim settle dream RECORD uses."""
    verify_line = ""
    if verdict == "supported" and os.environ.get(DEVIATE, "0").strip() == "1":
        try:
            import live_gaps

            verify_line = live_gaps.verify_protocol(verdict)
            if project is not None:
                live_gaps.tick_project(project, verdict)
                if callable(save_project):
                    save_project(project)
        except Exception as exc:  # noqa: BLE001
            log.warning("[RESEARCH-AWAKE] verify tick skipped: %s", exc)
            verify_line = ""
    if verdict:
        try:
            import research_loop

            if not research_loop.apply_verdict(
                paper,
                cid,
                verdict,
                str(run_id or ""),
                research_loop.stated_relation(claim_text),
                measurements,
            ):
                verdict = None
        except Exception as exc:  # noqa: BLE001
            log.warning("[RESEARCH-AWAKE] claim settle skipped: %s", exc)
            verdict = None
    if verdict:
        log.info("[RESEARCH-AWAKE] verdict %s on %s", verdict, cid)
    return {"verdict": verdict, "verify_line": verify_line}


def _tool_name(receipt: dict[str, Any]) -> str:
    arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    name = arguments.get("action") or call.get("name") or receipt.get("tool") or ""
    return name if isinstance(name, str) else ""


def _load_paper(brain: Any, paper: Any) -> Any:
    if paper is not None:
        return paper
    opener = getattr(brain, "_open_paper", None)
    if callable(opener):
        return opener()
    workspace = getattr(getattr(brain, "artificer", None), "workspace", None)
    if not workspace:
        return None
    from paper import Paper

    return Paper(os.path.join(str(workspace), "paper"))


def _load_project(brain: Any, project: Any) -> Any:
    if project is not None:
        return project
    state = getattr(brain, "state", None)
    if state is None or not hasattr(state, "load_project"):
        return None
    try:
        return state.load_project()
    except Exception:  # noqa: BLE001
        return None


def record_measurement(
    args: dict[str, Any] | None,
    *,
    brain: Any = None,
    paper: Any = None,
    project: Any = None,
    save_project: Callable[..., Any] | None = None,
    interrupted: Callable[[], bool] | None = None,
    request_open: bool | None = None,
    receipts: Any = None,
) -> dict[str, Any]:
    """Awake RECORD. Her claim id and her numbers. No sentence is written for her."""
    if not on():
        return {"recorded": False, "verdict": None, "verify_line": ""}
    if callable(interrupted) and interrupted():
        log.info("[RESEARCH-AWAKE] conversation preempted the record")
        return {"recorded": False, "verdict": None, "verify_line": "", "reason": "preempted"}
    import research_request

    if request_open is None:
        request_open = research_request.is_open()
    if not request_open:
        log.info("[RESEARCH-AWAKE] no open request; record not settled")
        return {"recorded": False, "verdict": None, "verify_line": "", "reason": "no request"}
    args = args if isinstance(args, dict) else {}
    measurements = args.get("measurements") if isinstance(args.get("measurements"), dict) else {}
    cid = str(args.get("claim") or "")
    held = _load_paper(brain, paper)
    if held is None or not cid:
        return {"recorded": False, "verdict": None, "verify_line": "", "reason": "no claim"}
    claim = held.get_claim(cid)
    if claim is None:
        return {"recorded": False, "verdict": None, "verify_line": "", "reason": "no claim"}
    text = str(claim.get("text") or "")
    verdict = judge_measurement(text, measurements)
    proj = _load_project(brain, project)
    saver = save_project
    if saver is None:
        state = getattr(brain, "state", None)
        saver = getattr(state, "save_project", None) if state is not None else None
    done = finish_verdict(
        held, str(claim.get("id") or cid), text, verdict, measurements,
        str(args.get("run_id") or ""), project=proj, save_project=saver,
    )
    try:
        held.save()
    except Exception:  # noqa: BLE001
        pass
    return {"recorded": True, **done}


def play_quiet_turn(
    receipts: list[Any] | None,
    *,
    interrupted: bool = False,
    brain: Any = None,
    paper: Any = None,
    project: Any = None,
    save_project: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """What the quiet agenda does with her turn once she has chosen.

    A conversation preempts the whole turn. Research tools spend a step.
    A record_measurement uses the shared judge path. An absent or expired
    request does nothing.
    """
    empty = {"consumed": 0, "verdict": None, "verify_line": ""}
    if not on():
        return empty
    if interrupted:
        log.info("[RESEARCH-AWAKE] conversation preempted the open request")
        return {**empty, "preempted": True}
    import research_request

    if not research_request.is_open():
        return {**empty, "reason": "no request"}
    consumed = 0
    verdict = None
    verify_line = ""
    for receipt in receipts or []:
        if not isinstance(receipt, dict) or receipt.get("success") is not True:
            continue
        name = _tool_name(receipt)
        arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
        if name in RESEARCH_TOOLS:
            query = str(arguments.get("query") or arguments.get("url") or arguments.get("topic") or "")
            if research_request.consume(query=query, summary=str(receipt.get("result") or "")[:300], tags=["awake"]):
                consumed += 1
                log.info("[RESEARCH-AWAKE] consumed a step on %s", name)
        if name == "record_measurement":
            result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
            if result.get("recorded"):
                verdict = result.get("verdict")
                verify_line = result.get("verify_line") or ""
            else:
                done = record_measurement(
                    arguments, brain=brain, paper=paper, project=project,
                    save_project=save_project, request_open=True,
                )
                verdict = done.get("verdict")
                verify_line = done.get("verify_line") or ""
    return {"consumed": consumed, "verdict": verdict, "verify_line": verify_line}
