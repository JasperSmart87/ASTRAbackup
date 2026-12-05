"""An open research request during free time, on the quiet agenda she already has.

research_request imports this module from inside is_open, and this module
reads that request back, so those imports stay inside the functions.
live_gaps is the installed package and is imported only when a measurement
is judged.
"""

from __future__ import annotations

import os
from typing import Any, Callable

SWITCH = "ASTRA_RESEARCH_AWAKE"
DEVIATE = "ASTRA_CLAIM_CRITERION_DEVIATE"
AFFORDANCE = "ASTRA_RESEARCH_QUIET_AFFORDANCE"
TTL_STATE = "ASTRA_RESEARCH_TTL_STATE"
RESEARCH_TOOLS = ("web_search", "read_url", "fetch_file", "run_python")
OFFERED_TOOLS = RESEARCH_TOOLS + ("record_measurement",)

class _AwakeLog:
    """Same words as before. log.get_logger is what the other tags write to astra.log."""

    def _sink(self):
        return __import__("log").get_logger("RESEARCH_AWAKE")

    def _text(self, msg: str, args: tuple[Any, ...]) -> str:
        return msg % args if args else msg

    def info(self, msg: str, *args: Any) -> None:
        self._sink().info(self._text(msg, args))

    def warning(self, msg: str, *args: Any) -> None:
        self._sink().warning(self._text(msg, args))


log = _AwakeLog()


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def affordance_on() -> bool:
    return on() and os.environ.get(AFFORDANCE, "0").strip() == "1"


def ttl_state_on() -> bool:
    return os.environ.get(TTL_STATE, "0").strip() == "1"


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


def offered_tool_names() -> tuple[str, ...]:
    """Stable names of the tools that can spend a step, plus record_measurement."""
    return tuple(sorted(OFFERED_TOOLS))


def affordance_block() -> str:
    """A short factual option for a quiet turn. Empty when the switch is off or the request is not open."""
    if not affordance_on():
        return ""
    import research_request

    if not research_request.is_open():
        return ""
    state = research_request.read()
    topic = str(state.get("topic") or "").strip() or "(none)"
    by = str(state.get("by") or "").strip() or "unknown"
    try:
        remaining = int(state.get("remaining") or 0)
    except (TypeError, ValueError):
        remaining = 0
    try:
        max_steps = int(state.get("max_steps") or remaining)
    except (TypeError, ValueError):
        max_steps = remaining
    tools = ", ".join(offered_tool_names())
    return (
        f"\nOpen inquiry, from {by}. Topic: {topic}. "
        f"Steps remaining: {remaining} of {max_steps}. "
        f"Tools that can spend a step: {tools}.\n"
    )


def insert_into_prompt(prompt: str) -> str:
    """Place the affordance next to the activity list, not after later data blocks."""
    block = affordance_block()
    if not block:
        return prompt
    text = str(prompt)
    mark = "These are your saved solo activities: "
    start = text.find(mark)
    if start >= 0:
        pos = start + len(mark)
        if pos < len(text) and text[pos] in "[{":
            try:
                import json
                _, end = json.JSONDecoder().raw_decode(text[pos:])
                at = pos + end
                return text[:at] + block + text[at:]
            except (ValueError, TypeError):
                pass
        nl = text.find("\n", start)
        if nl >= 0:
            return text[:nl] + block + text[nl:]
    nl = text.find("\n")
    if nl >= 0:
        return text[:nl] + block + text[nl:]
    return text + block


def include_offered_tools(names: set[str] | None) -> set[str]:
    """Union the inquiry tools into a selective_tools name set. Identity when the switch is off or no request is open."""
    out = set(names or ())
    if not affordance_on():
        return out
    import research_request

    if not research_request.is_open():
        return out
    out.update(OFFERED_TOOLS)
    return out


def extend_daily(daily: dict[str, Any] | None) -> dict[str, Any] | None:
    """Ensure the offered tools have schemas on a quiet daily bundle. Unchanged when the switch is off."""
    if not daily or not affordance_on():
        return daily
    import research_request

    if not research_request.is_open():
        return daily
    result = dict(daily)
    schema = list(daily.get("schema") or [])
    have = {row["function"]["name"] for row in schema if isinstance(row, dict) and isinstance(row.get("function"), dict)}
    extra = []
    if "record_measurement" not in have:
        extra.append(record_schema())
    try:
        import code_tools

        if code_tools.enabled():
            for row in code_tools.CODE_SCHEMAS:
                name = row["function"]["name"]
                if name in OFFERED_TOOLS and name not in have:
                    extra.append(row)
                    have.add(name)
    except Exception:
        pass
    try:
        import file_tools

        for row in file_tools.tool_schemas():
            name = row["function"]["name"]
            if name == "fetch_file" and name not in have:
                extra.append(row)
                have.add(name)
    except Exception:
        pass
    if "fetch_file" not in have:
        extra.append({
            "type": "function",
            "function": {
                "name": "fetch_file",
                "description": "Download one public file into the workspace inbox and return its path, type, size, and sha256.",
                "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"], "additionalProperties": False},
            },
        })
    result["schema"] = schema + extra
    return result


def log_offered(remaining: Any = None) -> None:
    if not affordance_on():
        return
    import research_request

    if remaining is None:
        try:
            remaining = research_request.read().get("remaining")
        except Exception:
            remaining = None
    log.info(
        "[RESEARCH-AWAKE] [ASTRA_RESEARCH_QUIET_AFFORDANCE] offered: tools=[%s] remaining=%s",
        ", ".join(offered_tool_names()),
        remaining,
    )


def log_expired(charged: float, limit: float) -> None:
    log.info(
        "[RESEARCH-AWAKE] [ASTRA_RESEARCH_TTL_STATE] expired: free_charged_s=%.0f limit_s=%.0f",
        charged,
        limit,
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
        import research_request as _rr_pre

        if not ttl_state_on() or _rr_pre.is_open():
            log.info("[RESEARCH-AWAKE] conversation preempted the open request")
        return {**empty, "preempted": True}
    import research_request

    if not research_request.is_open():
        return {**empty, "reason": "no request"}
    consumed = 0
    verdict = None
    verify_line = ""
    _read_step = set()
    for receipt in receipts or []:
        if not isinstance(receipt, dict) or receipt.get("success") is not True:
            continue
        name = _tool_name(receipt)
        arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
        _charge = name in RESEARCH_TOOLS
        if name in ("read_url", "fetch_file", "read_document"):
            # file_arrival imports live_gaps, which imports file_arrival.
            import file_arrival as _fa_step
            _key = _fa_step.document_key(receipt)
            if _key in _read_step:
                _charge = False
            elif name in RESEARCH_TOOLS:
                _read_step.add(_key)
        if _charge:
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
