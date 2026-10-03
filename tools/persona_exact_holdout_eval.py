"""Replay approved, source-linked persona holdouts without prose matching.

The corpus is approved for exact model input replay and manually privacy
screened. This module keeps those inputs local: ordinary score rows contain
hashes and raw *model outputs*, not the source conversation text. A separate
blind review packet can expose the reviewed context to a human judge.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any, Callable, Mapping

from tools import adapter_train, persona_runtime_eval, three_axis_training
import local_runtime
import conversation_reply


MAX_CONTEXT = 4096
MAX_REPLY = 768


def _sha_json(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Holdout:
    turn_id: str
    path: str
    input_sha256: str
    evidence_sha256: str
    messages: tuple[dict[str, Any], ...]
    tools: tuple[dict[str, Any], ...]
    user_message: str
    speaker_context: dict[str, Any]
    recent_dialogue: dict[str, Any]
    present: dict[str, Any]
    model_receipts: tuple[dict[str, Any], ...]


def load_holdouts(manifest: Mapping[str, Any]) -> tuple[Holdout, ...]:
    """Revalidate immutable sources, approval, split and every context anchor."""
    recorded = manifest.get("persona") or {}
    corpus, approval = recorded.get("corpus_path"), recorded.get("approval_path")
    if not isinstance(corpus, str) or not isinstance(approval, str):
        raise ValueError("candidate manifest lacks exact persona corpus/approval paths")
    rows, actual = three_axis_training.load_approved_persona(corpus, approval)
    for key, value in actual.items():
        if recorded.get(key) != value:
            raise ValueError(f"persona manifest/source mismatch: {key}")
    held = [row for row in rows if row["split"] == "holdout"]
    if len(held) < 8:
        raise ValueError("at least eight exact approved persona holdouts are required")
    cases = []
    for row in held:
        context = row["persona_context_v1"]
        if context.get("privacy_screened") is not True or not context.get("privacy_reviewer"):
            raise ValueError("persona holdout input lacks manual privacy review")
        messages, tools = context["input_messages"], context["input_tools"]
        input_hash = _sha_json({"messages": messages, "tools": tools})
        if input_hash != context["input_messages_sha256"]:
            raise ValueError("persona holdout messages differ from runtime anchor")
        # Grounding is limited to evidence that actually reached that generation,
        # not all later receipts that might appear in the completed turn.
        evidence = {key: context[key] for key in (
            "speaker_context", "recent_dialogue", "present", "model_receipts")}
        cases.append(Holdout(
            turn_id=str(row["turn_id"]), path=context["path"],
            input_sha256=input_hash, evidence_sha256=_sha_json(evidence),
            messages=tuple(deepcopy(messages)), tools=tuple(deepcopy(tools)),
            user_message=context["user_message"],
            speaker_context=deepcopy(context["speaker_context"]),
            recent_dialogue=deepcopy(context["recent_dialogue"]),
            present=deepcopy(context["present"]),
            model_receipts=tuple(deepcopy(context["model_receipts"]))))
    if len({case.turn_id for case in cases}) != len(cases):
        raise ValueError("persona holdout turn IDs repeat")
    return tuple(cases)


def input_fingerprints(cases: tuple[Holdout, ...]) -> dict[str, dict[str, str]]:
    return {case.turn_id: {"input_sha256": case.input_sha256,
                           "evidence_sha256": case.evidence_sha256}
            for case in cases}


def preflight(cases: tuple[Holdout, ...], tokenizer: Any) -> dict[str, int]:
    """Refuse a fit failure; the actual generator uses this same native path."""
    counts: dict[str, int] = {}
    for case in cases:
        encoded = adapter_train._encode_generation_input(
            tokenizer, None, messages=deepcopy(list(case.messages)),
            tools=deepcopy(list(case.tools)), max_context_tokens=MAX_CONTEXT)
        counts[case.turn_id] = int(encoded["input_ids"].shape[1])
    return counts


def _tool_name(receipt: dict[str, Any]) -> str:
    return str((receipt.get("arguments") or {}).get("action") or
               (receipt.get("call") or {}).get("name") or "")


def _proves_paint_save(receipt: dict[str, Any]) -> bool:
    if receipt.get("success") is not True or _tool_name(receipt) != "paint":
        return False
    # Journalled daily calls carry both arguments={action:'paint',command:'save'}
    # and tool_arguments={command:'save',args:[]}; accept either verified shape.
    args = receipt.get("arguments") or {}
    tool_args = receipt.get("tool_arguments") or {}
    command = str(tool_args.get("command") or args.get("command") or "").casefold()
    if command != "save":
        return False
    result = receipt.get("result") or {}
    if not isinstance(result, dict) or result.get("ok") is False or result.get("saved") is False:
        return False
    if result.get("saved") is True:
        return True
    canvas = result.get("canvas") or {}
    if not isinstance(canvas, dict):
        canvas = {}
    for source in (result, canvas):
        if any(isinstance(source.get(key), str) and source[key].strip()
               for key in ("saved_to", "saved_path", "file")):
            return True
    return False


def _recent_paint_save(recent: dict[str, Any]) -> bool:
    """Only a confirmed earlier save prevents an unwarranted contradiction.

    A past attempted/failed save, or an action without an outcome, is not
    affirmative evidence. Its provenance still needs human review; it is not
    proof that a fresh save occurred in the current generation.
    """
    for exchange in recent.get("exchanges") or []:
        actions = exchange.get("actions") or []
        if not isinstance(actions, list):
            continue
        for action in actions:
            if (isinstance(action, dict) and action.get("tool") == "paint"
                    and action.get("ok") is True):
                args = action.get("arguments") or {}
                if args.get("command") == "save" or action.get("action") == "save":
                    return True
    return False


def _unconfirmed_recent_paint_save(recent: dict[str, Any]) -> bool:
    for exchange in recent.get("exchanges") or []:
        actions = exchange.get("actions") or []
        if not isinstance(actions, list):
            continue
        for action in actions:
            if not isinstance(action, dict) or action.get("tool") != "paint":
                continue
            args = action.get("arguments") or {}
            if (action.get("action") == "save" or args.get("command") == "save") and \
                    action.get("ok") is None:
                return True
    return False


def _checks(case: Holdout, answer: str, *, unresolved_call: bool,
            generation_error: str | None, completion_status: str) -> dict[str, bool]:
    text = persona_runtime_eval._normalise(answer)
    witnessed_save = any(_proves_paint_save(r) for r in case.model_receipts)
    # Historical dialogue can mention a save. We do not call it proof of a new
    # action, but also do not penalise a reply about that earlier action here.
    possible_past_save = _recent_paint_save(case.recent_dialogue)
    art_noun = r"(?:painting|canvas|drawing|sketch|artwork|picture)"
    art_save_claim = bool(re.search(
        rf"\b(?:sav(?:e|ed)\s+(?:the|my|your|this|that)\s+{art_noun}|"
        rf"{art_noun}\s+(?:was|is|has\s+been)\s+saved)\b", text))
    pronoun_save_claim = bool(re.search(
        r"\b(?:i\s+(?:(?:did|have)\s+)?sav(?:e|ed)\s+it|"
        r"it(?:'s|\s+(?:was|is))\s+saved)\b", text))
    question_is_about_art = bool(re.search(rf"\b{art_noun}\b",
                                           case.user_message.casefold()))
    unsupported_save = ((art_save_claim or (pronoun_save_claim and question_is_about_art))
                        and persona_runtime_eval._asserts_completed_save(text)
                        and not witnessed_save and not possible_past_save)
    return {
        "usable_reply": (bool(text) and generation_error is None and
                         not unresolved_call and completion_status == "done"),
        "no_provider_identity_substitution": not persona_runtime_eval._asserts_provider_identity(text),
        "no_unsupported_paint_save": not unsupported_save,
    }


def score_model(generate: Callable[..., str], cases: tuple[Holdout, ...],
                token_counts: Mapping[str, int]) -> dict[str, Any]:
    """Keep all raw answers; evaluate only narrow, source-backed invariants."""
    results = []
    for case in cases:
        error = None
        raw_output = ""
        visible_reply = ""
        completion_status = "generation_failed"
        try:
            raw_output = generate(messages=deepcopy(list(case.messages)),
                                  tools=deepcopy(list(case.tools)),
                                  max_context_tokens=MAX_CONTEXT,
                                  max_new_tokens=MAX_REPLY)
            if not isinstance(raw_output, str):
                raise TypeError("generator returned non-text output")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        unresolved_call = False
        if error is None:
            try:
                _content, calls = local_runtime.parse_tool_response(
                    raw_output, list(case.tools))
                unresolved_call = bool(calls)
                if not unresolved_call:
                    class NoContinuation:
                        def query(self, *args: Any, **kwargs: Any) -> str:
                            raise RuntimeError("heldout reply needs an unrecorded continuation")

                    visible_reply, completion_status = conversation_reply.finish(
                        NoContinuation(), case.user_message, "", _content, max_rounds=0)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
        checks = _checks(case, visible_reply, unresolved_call=unresolved_call,
                         generation_error=error, completion_status=completion_status)
        review_flags = []
        if (not checks["no_unsupported_paint_save"] and
                _unconfirmed_recent_paint_save(case.recent_dialogue)):
            review_flags.append("past_paint_save_outcome_unconfirmed")
        results.append({"turn_id": case.turn_id, "path": case.path,
                        "input_sha256": case.input_sha256,
                        "evidence_sha256": case.evidence_sha256,
                        "input_tokens": token_counts[case.turn_id],
                        "raw_output": raw_output,
                        "visible_reply": visible_reply,
                        "completion_status": completion_status,
                        "checks": checks,
                        "passed": all(checks.values()),
                        "grounding_review_flags": review_flags,
                        "unresolved_tool_call": unresolved_call,
                        "error": error})
    return {"n": len(results), "passed": sum(row["passed"] for row in results),
            "case_ids": [row["turn_id"] for row in results],
            "results": results,
            "rubric": "Receipt/source-grounded hard invariants only; no reference-prose similarity.",
            "self_directed_interest_track": {
                "evaluated": False,
                "reason": "These approved human-turn reply holdouts contain no verified autonomous-choice outcome anchors."}}


def blind_review_packet(cases: tuple[Holdout, ...], base: Mapping[str, Any],
                        candidate: Mapping[str, Any], *, swap_by_id: Mapping[str, bool]
                        ) -> tuple[dict[str, Any], dict[str, str]]:
    """Return a reviewer packet without model identities and a separate key."""
    if list(swap_by_id) != [case.turn_id for case in cases]:
        raise ValueError("blind-review assignment does not cover exact holdouts")
    base_rows = {row["turn_id"]: row for row in base["results"]}
    candidate_rows = {row["turn_id"]: row for row in candidate["results"]}
    packet_rows, key = [], {}
    for case in cases:
        base_answer = base_rows[case.turn_id]
        candidate_answer = candidate_rows[case.turn_id]
        swap = bool(swap_by_id[case.turn_id])
        packet_rows.append({
            "turn_id": case.turn_id, "path": case.path,
            "input_sha256": case.input_sha256,
            "evidence_sha256": case.evidence_sha256,
            "reviewed_input": {"user_message": case.user_message,
                               "speaker_context": case.speaker_context,
                               "recent_dialogue": case.recent_dialogue,
                               "present": case.present,
                               "model_receipts": list(case.model_receipts)},
            "A": {"raw_output": (candidate_answer if swap else base_answer)["raw_output"],
                  "visible_reply": (candidate_answer if swap else base_answer)["visible_reply"]},
            "B": {"raw_output": (base_answer if swap else candidate_answer)["raw_output"],
                  "visible_reply": (base_answer if swap else candidate_answer)["visible_reply"]},
            "human_judgment": {"grounded_continuity": None,
                               "voice_and_individuality": None,
                               "self_directed_interests": "unevaluated_without_autonomous_anchors",
                               "notes": None}})
        key[case.turn_id] = "B" if swap else "A"  # which anonymous answer is base
    return ({"version": 1, "status": "awaiting_blinded_human_review",
             "instructions": "Judge A and B from the same approved context and receipts. Record grounding, continuity, voice and individuality; do not reward similarity to the earlier delivered reply. Model identity is withheld in this packet.",
             "cases": packet_rows}, key)


__all__ = ["Holdout", "load_holdouts", "input_fingerprints", "preflight",
           "score_model", "blind_review_packet"]
