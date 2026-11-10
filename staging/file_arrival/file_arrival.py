"""File arrival as a percept, one inbox read route, and one action-claim revision.

Switches default off. Nothing here writes a sentence for her to say.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable

ARRIVAL = "ASTRA_FILE_ARRIVAL_EVENT"
ROUTE = "ASTRA_FILE_READ_ROUTE"
GROUND = "ASTRA_ACTION_CLAIM_GROUND"

DECISIONS: list[str] = []
UPLOADS: list[dict[str, Any]] = []

_LOG = logging.getLogger("file_arrival")
_READ_TOOLS = {
    "read_document", "read_workspace_file", "read_url", "read_file",
    "look_at_image", "observe_room", "inspect_url_image",
}
_CHECK_TOOLS = _READ_TOOLS | {"list_inbox", "list_workspace_files", "list_project_files", "fetch_file"}
_SAVE_TOOLS = {"fetch_file", "save_person", "correct_person", "write_file", "patch_file"}
_SEND_TOOLS = {"discord"}
_RUN_TOOLS = {"run_python", "calculate", "reason"}
_VERBS = {
    "read": _READ_TOOLS,
    "opened": _READ_TOOLS,
    "looked": _READ_TOOLS,
    "checked": _CHECK_TOOLS,
    "saved": _SAVE_TOOLS,
    "sent": _SEND_TOOLS,
    "posted": _SEND_TOOLS,
    "replied": _SEND_TOOLS,
    "ran": _RUN_TOOLS,
}
_CLAIM = re.compile(
    r"\bI(?:['’]ve| have)\s+(?!not\b)(?:just\s+|already\s+)?"
    r"(read|opened|looked|checked|saved|sent|posted|replied|ran)\b",
    re.I,
)
_DATED = re.compile(
    r"\b(?:earlier|yesterday|previously|tomorrow|later|next time|last time)\b",
    re.I,
)


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def _log_decision(kind: str) -> None:
    DECISIONS.append(kind)
    _LOG.info("action-claim %s", kind)


def speech_override(saved_fact: str | None, caption: str, arrival_on: bool) -> str | None:
    """What may stand in for an empty Discord body.

    With arrival on, the save is an event. It is never their words.
    With arrival off, a file-only message still uses the save fact, as file-read does.
    """
    if arrival_on:
        return None
    if str(caption or "").strip():
        return None
    text = " ".join(str(saved_fact or "").split())
    return text or None


def note_saved(workspace: str, saved: dict[str, Any], *, who: str, original_name: str) -> None:
    """Append one arrival percept. The sidecar already holds unread."""
    if not on(ARRIVAL) or not workspace:
        return
    folder = os.path.join(workspace, "inbox")
    os.makedirs(folder, exist_ok=True)
    row = {
        "who": who,
        "name": original_name,
        "type": saved.get("type"),
        "bytes": saved.get("bytes"),
        "sha256": saved.get("sha256"),
        "path": saved.get("path"),
        "unread": True,
    }
    with open(os.path.join(folder, "_arrivals.jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _sidecars(workspace: str) -> list[tuple[str, dict[str, Any]]]:
    rows = []
    root = os.path.join(workspace, "inbox")
    if not os.path.isdir(root):
        return rows
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".json") or name.startswith("_"):
                continue
            full = os.path.join(dirpath, name)
            try:
                row = json.loads(Path(full).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(row, dict) and row.get("sha256"):
                rows.append((full, row))
    return rows


def recent_events(workspace: str = "") -> list[dict[str, Any]]:
    """Unread arrivals she can perceive. Empty when the switch is off."""
    if not on(ARRIVAL):
        return []
    if not workspace:
        try:
            import file_tools
            workspace = file_tools.workspace_dir()
        except Exception:
            return []
    events = []
    for _path, row in _sidecars(workspace):
        if "unread" not in row:
            continue
        events.append({
            "who": row.get("who"),
            "name": row.get("original_name"),
            "type": row.get("type"),
            "bytes": row.get("bytes"),
            "sha256": row.get("sha256"),
            "path": row.get("workspace_path"),
            "unread": bool(row.get("unread")),
            "read": bool(row.get("read")),
        })
    return events


def note_read(workspace: str, relative: str, body: dict[str, Any]) -> None:
    """A real page read clears unread and records coverage. Arrival alone does not."""
    if not (on(ARRIVAL) or on(ROUTE)):
        return
    relative = str(relative or "").replace("\\", "/")
    page = body.get("page")
    offset = body.get("offset")
    for full, row in _sidecars(workspace):
        if str(row.get("workspace_path") or "").replace("\\", "/") != relative:
            continue
        coverage = row.get("coverage") if isinstance(row.get("coverage"), dict) else {"pages": [], "offsets": []}
        pages = list(coverage.get("pages") or [])
        offsets = list(coverage.get("offsets") or [])
        if isinstance(page, int) and page not in pages:
            pages.append(page)
        if isinstance(offset, int) and offset not in offsets:
            offsets.append(offset)
        row["unread"] = False
        row["read"] = True
        row["coverage"] = {"pages": pages, "offsets": offsets}
        with open(full, "w", encoding="utf-8") as handle:
            json.dump(row, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        _mark_arrival_read(workspace, relative)
        return


def _mark_arrival_read(workspace: str, relative: str) -> None:
    path = os.path.join(workspace, "inbox", "_arrivals.jsonl")
    if not os.path.isfile(path):
        return
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            out.append(line)
            continue
        if isinstance(row, dict) and row.get("path") == relative:
            row["unread"] = False
        out.append(json.dumps(row, ensure_ascii=False) if isinstance(row, dict) else line)
    Path(path).write_text("\n".join(out) + ("\n" if out else ""), encoding="utf-8")


def log_upload(record: dict[str, Any]) -> None:
    """One accept/reject line. No file bytes and no header values."""
    if not on(ARRIVAL):
        return
    safe = {
        "status": record.get("status"),
        "origin_ok": bool(record.get("origin_ok")),
        "referer_ok": bool(record.get("referer_ok")),
        "loopback": bool(record.get("loopback")),
        "bytes": record.get("bytes"),
        "type": record.get("type") or "",
        "path": record.get("path") or "",
        "reason": str(record.get("reason") or "")[:180],
    }
    UPLOADS.append(safe)
    _LOG.info(
        "file_upload status=%s origin_ok=%s referer_ok=%s loopback=%s bytes=%s type=%s path=%s reason=%s",
        safe["status"], int(safe["origin_ok"]), int(safe["referer_ok"]), int(safe["loopback"]),
        safe["bytes"], safe["type"], safe["path"], safe["reason"],
    )


def _inbox_rows(workspace: str) -> list[dict[str, Any]]:
    return [row for _full, row in _sidecars(workspace)]


def _bare_hits(workspace: str, name: str) -> list[dict[str, Any]]:
    base = os.path.basename(str(name or "").replace("\\", "/"))
    hits = []
    for row in _inbox_rows(workspace):
        original = os.path.basename(str(row.get("original_name") or ""))
        stored = os.path.basename(str(row.get("workspace_path") or ""))
        if base and base in {original, stored}:
            hits.append(row)
    return hits


def resolve_inbox(workspace: str, filename: str) -> str | None:
    """An inbox path, or a bare name that matches one inbox file. None means not an inbox read."""
    raw = str(filename or "").replace("\\", "/").strip()
    if not raw:
        return None
    import file_tools
    file_tools.resolve_path(workspace, raw)
    if raw.startswith("inbox/") or raw == "inbox":
        full, relative = file_tools.resolve_path(workspace, raw)
        if not os.path.isfile(full):
            raise ValueError("The path is not a file in the workspace.")
        return relative
    if "/" in raw:
        return None
    hits = _bare_hits(workspace, raw)
    if len(hits) == 1:
        return str(hits[0].get("workspace_path") or "")
    if len(hits) > 1:
        raise ValueError("That name matches more than one inbox file.")
    return None


def route_read(filename: str, workspace: str, *, page: int = 1, offset: int = 0) -> dict[str, Any] | None:
    """Read one inbox file, or None so the project scratch path still runs."""
    if not on(ROUTE):
        return None
    relative = resolve_inbox(workspace, filename)
    if not relative:
        return None
    import file_tools
    full, relative = file_tools.resolve_path(workspace, relative)
    data = Path(full).read_bytes()
    kind = file_tools.sniff(data, relative, "")
    if kind in {"pdf", "docx", "html", "htm", "png", "jpg", "jpeg", "webp", "gif"}:
        return file_tools.read_document(relative, workspace=workspace, page=page, offset=offset)
    if kind in {"txt", "md", "csv", "json"}:
        window = file_tools._text_window(full, int(offset or 0), kind)
        body = {"path": relative, "type": kind, "sha256": __import__("hashlib").sha256(data).hexdigest(), "read": True, **window}
        note_read(workspace, relative, body)
        return body
    raise ValueError("The file type is not one that can be read.")


def route_list(workspace: str) -> list[dict[str, Any]]:
    rows = []
    for row in _inbox_rows(workspace):
        rows.append({
            "path": row.get("workspace_path"),
            "name": row.get("original_name"),
            "type": row.get("type"),
            "bytes": row.get("bytes"),
            "sha256": row.get("sha256"),
            "unread": row.get("unread"),
            "where": "inbox",
        })
    return rows


def extend_read_route(daily: dict[str, Any] | None, user_text: str = "", workspace: str = "") -> dict[str, Any] | None:
    """Offer inbox files on the project read tools. Other paths stay on the scratch execute."""
    del user_text
    if not on(ROUTE) or not isinstance(daily, dict) or not callable(daily.get("execute")):
        return daily
    if not workspace:
        try:
            import file_tools
            workspace = file_tools.workspace_dir()
        except Exception:
            workspace = ""
    original = daily["execute"]

    def execute(name, args):
        if name == "read_workspace_file" and workspace:
            found = route_read(_path_of(args), workspace, page=_int(args, "page", 1), offset=_int(args, "offset", 0))
            if found is not None:
                return found
        if name == "list_workspace_files" and workspace:
            base = original(name, args)
            extra = route_list(workspace)
            if isinstance(base, dict):
                files = list(base.get("files") or base.get("entries") or [])
                return {**base, "files": files + extra, "inbox": extra}
            if isinstance(base, list):
                return list(base) + extra
            return {"files": extra, "inbox": extra}
        return original(name, args)

    schema = _align_schema(daily.get("schema"))
    return dict(daily, execute=execute, schema=schema)


def _path_of(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    for key in ("path", "filename", "name", "file", "relative"):
        if args.get(key):
            return str(args[key])
    return ""


def _int(args: Any, key: str, default: int) -> int:
    if not isinstance(args, dict):
        return default
    try:
        return int(args.get(key) or default)
    except (TypeError, ValueError):
        return default


def _align_schema(schema: Any) -> Any:
    if not isinstance(schema, list):
        return schema
    extra = {
        "read_workspace_file": (
            " Also reads one astra_workspace inbox file: an inbox/ path, or a bare name that matches one inbox file. "
            "pdf, docx, html, and images go through read_document. Other paths stay project artifacts."
        ),
        "list_workspace_files": " Also lists astra_workspace inbox files beside project artifacts.",
        "read_document": " The same inbox file can be read with read_workspace_file.",
        "list_inbox": " The same files can be read with read_workspace_file.",
    }
    aligned = []
    for item in schema:
        if not isinstance(item, dict):
            aligned.append(item)
            continue
        fn = item.get("function")
        if not isinstance(fn, dict) or fn.get("name") not in extra:
            aligned.append(item)
            continue
        desc = str(fn.get("description") or "")
        addition = extra[fn["name"]]
        if addition.strip() in desc:
            aligned.append(item)
            continue
        aligned.append({**item, "function": {**fn, "description": desc + addition}})
    return aligned


def _clause(draft: str, start: int, end: int) -> str:
    left = max(draft.rfind(mark, 0, start) for mark in (".", "!", "?", "\n")) + 1
    rights = [draft.find(mark, end) for mark in (".", "!", "?", "\n")]
    right = min((value for value in rights if value >= 0), default=len(draft))
    return draft[left:right]


def claim_verbs(draft: str) -> list[str]:
    """Completed first-person verbs in this draft. Quoted or dated clauses are skipped."""
    if not isinstance(draft, str) or not draft:
        return []
    found = []
    for match in _CLAIM.finditer(draft):
        if draft[:match.start()].count('"') % 2:
            continue
        if _DATED.search(_clause(draft, match.start(), match.end())):
            continue
        verb = match.group(1).lower()
        if verb not in found:
            found.append(verb)
    return found


def _tool_name(receipt: dict[str, Any]) -> str:
    arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    name = arguments.get("action") or call.get("name") or ""
    return name if isinstance(name, str) else ""


def _supported(verb: str, receipts: list[Any]) -> bool:
    tools = _VERBS.get(verb, set())
    for receipt in receipts:
        if not isinstance(receipt, dict) or receipt.get("success") is not True:
            continue
        if _tool_name(receipt) not in tools:
            continue
        result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
        if verb in {"sent", "posted", "replied"}:
            if result.get("status") == "queued" or result.get("sent") is True:
                return True
            continue
        if verb == "saved" and result.get("saved") is False:
            continue
        if verb in {"read", "opened", "looked"} and result.get("read") is False:
            continue
        return True
    return False


def unsupported(draft: str, receipts: list[Any]) -> bool:
    if not on(GROUND):
        return False
    return any(not _supported(verb, receipts) for verb in claim_verbs(draft))


def assess(draft: str, receipts: list[Any]) -> str:
    """supported, unsupported, or none. Off is none, so nothing is rewritten."""
    if not on(GROUND):
        return "none"
    verbs = claim_verbs(draft)
    if not verbs:
        return "none"
    if all(_supported(verb, receipts) for verb in verbs):
        return "supported"
    return "unsupported"


def _read_claim(draft: str) -> bool:
    return any(verb in {"read", "opened", "looked", "checked"} for verb in claim_verbs(draft))


def prepare_revision(initial, draft_conflict, action_states, receipts):
    """One chance to ground a draft before the existing receipt finalizer runs.

    A supported draft is left as it is. An unsupported read may take one real
    read, then the existing finalizer does the single reword. No sentence is written here.
    """
    if not on(GROUND) or draft_conflict:
        return initial, draft_conflict, action_states
    status = assess(initial if isinstance(initial, str) else "", receipts)
    if status == "none":
        return initial, draft_conflict, action_states
    if status == "supported":
        _log_decision("supported")
        return initial, draft_conflict, action_states
    _log_decision("unsupported")
    record = None
    if isinstance(initial, str) and _read_claim(initial):
        record = _one_read(receipts)
        if record is not None:
            receipts.append(record)
            action_states = list(action_states) + [{
                "tool": "read_document",
                "operation": "",
                "call_state": "completed" if record.get("success") else "failed",
                "effect_state": "completed" if record.get("success") else "failed",
                "basis": "One inbox page was read on this pass.",
            }]
            _log_decision("acted once")
    return initial, {
        "tool": "read_document" if record else "",
        "operation": "",
        "reason": "unsupported_action",
        "call_state": "absent",
        "effect_state": "absent",
        "acted": record is not None,
        "record": record.get("result") if isinstance(record, dict) else None,
    }, action_states


def _one_read(receipts: list[Any]) -> dict[str, Any] | None:
    """Read the newest unread inbox file once, when a read tool is switched on."""
    if not (on("ASTRA_FILE_READ") or on(ROUTE)):
        return None
    if any(_tool_name(r) in _READ_TOOLS and r.get("success") for r in receipts if isinstance(r, dict)):
        return None
    try:
        import file_tools
        workspace = file_tools.workspace_dir()
    except Exception:
        return None
    pending = [row for row in recent_events(workspace) if row.get("unread") and row.get("path")]
    if not pending:
        return None
    path = str(pending[-1]["path"])
    try:
        if on("ASTRA_FILE_READ"):
            result = file_tools.read_document(path, workspace=workspace, page=1)
        else:
            result = route_read(path, workspace, page=1)
    except Exception as exc:
        return {"arguments": {"action": "read_document", "path": path}, "success": False, "error": str(exc)[:180]}
    if not isinstance(result, dict):
        return None
    return {"arguments": {"action": "read_document", "path": path}, "tool_arguments": {"path": path}, "result": result, "success": bool(result.get("read"))}


def settle_text(raw: str, receipts: list[Any], draft_conflict: Any) -> str | None:
    """After the one revision. None means this switch does not own the draft.

    An unsupported claim is not returned. The canned receipt sentence is not written here.
    """
    if not on(GROUND):
        return None
    ours = isinstance(draft_conflict, dict) and draft_conflict.get("reason") == "unsupported_action"
    if draft_conflict and not ours:
        return None
    if not ours and assess(raw, receipts) != "unsupported":
        return None
    if assess(raw, receipts) == "unsupported":
        _log_decision("stopped")
        return ""
    _log_decision("revised")
    return raw


def revise_once(draft: str, receipts: list[Any], *, reword: Callable[..., str] | None, act: Callable[[], Any] | None = None) -> dict[str, Any]:
    """The same one pass the reply hook uses, with the model and the read supplied by the caller."""
    if not on(GROUND):
        return {"text": draft, "decision": "off"}
    status = assess(draft, receipts)
    if status == "supported":
        _log_decision("supported")
        return {"text": draft, "decision": "supported"}
    if status == "none":
        return {"text": draft, "decision": "no-claim"}
    _log_decision("unsupported")
    current = list(receipts)
    acted = False
    if act is not None and _read_claim(draft):
        receipt = act()
        if isinstance(receipt, dict):
            current.append(receipt)
            acted = True
            _log_decision("acted once")
    text = reword(draft, current) if reword is not None else draft
    if assess(text, current) == "unsupported":
        _log_decision("stopped")
        return {"text": "", "decision": "stopped", "receipts": current}
    if not acted:
        _log_decision("revised")
    return {"text": text, "decision": "acted once" if acted else "revised", "receipts": current}
