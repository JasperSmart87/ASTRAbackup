"""File arrival as a percept, one inbox read route, and one action-claim revision.

Switches default off. Nothing here writes a sentence for her to say.
"""

from __future__ import annotations

import json
import logging
import log
import os
import re
from pathlib import Path
from typing import Any, Callable

ARRIVAL = "ASTRA_FILE_ARRIVAL_EVENT"
ARRIVAL_TURN = "ASTRA_DISCORD_FILE_ARRIVAL_TURN"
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
    r"(?P<verb>read|opened|looked|checked|saved|sent|posted|replied|ran|run)\b"
    r"(?P<rest>[^.!?\n]*)",
    re.I,
)
# A concrete resource is an object her tools can act on. Topic idioms
# ("read about", "looked forward") and clock-checks have no such object.
_RESOURCE = re.compile(
    r"\b(?:files?|documents?|pages?|messages?|experiments?|attachments?|"
    r"inbox|pdfs?|docx|images?|photos?|papers?|scripts?)\b",
    re.I,
)
_IDIOM_PARTICLE = re.compile(r"^(?:about|forward)\b", re.I)
MAX_UNREAD = 8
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


def arrival_event_text(saved_fact: str | None) -> str:
    """Frame a save fact as an arrival event, not as the sender's words."""
    fact = " ".join(str(saved_fact or "").split())
    if not fact:
        return ""
    if fact.lower().startswith("file arrival event:"):
        return fact
    return "File arrival event: " + fact


def captionless_arrival_text(saved_fact: str | None, caption: str, *, arrival_on: bool = False) -> str | None:
    """Turn text for a caption-less file. None when a caption already carries the message."""
    if os.environ.get(ARRIVAL_TURN, "0").strip() != "1":
        _claim_log(ARRIVAL_TURN, "skipped", "switch off")
        return speech_override(saved_fact, caption, arrival_on)
    if str(caption or "").strip():
        _claim_log(ARRIVAL_TURN, "passed", "a caption already carries this message; no arrival turn text")
        return None
    text = arrival_event_text(saved_fact)
    if not text:
        _claim_log(ARRIVAL_TURN, "skipped", "no file was saved")
        return None
    _claim_log(ARRIVAL_TURN, "passed", "a caption-less file is framed as an arrival event")
    return text


def log_arrival_turn_route(result: str | None, caption: str, saved_fact: str | None) -> None:
    """One routing line after consider(): fired only when a caption-less addressed file becomes a turn."""
    if os.environ.get(ARRIVAL_TURN, "0").strip() != "1":
        return
    if str(caption or "").strip():
        return
    if not " ".join(str(saved_fact or "").split()):
        return
    if result == "queued":
        _claim_log(ARRIVAL_TURN, "fired", "a caption-less addressed file starts a turn from the arrival event")
        return
    if result == "unaddressed":
        _claim_log(ARRIVAL_TURN, "passed", "the file was saved; the message is not addressed to her")
        return
    if result in {"dup", "flood", "full", "bad"}:
        _claim_log(ARRIVAL_TURN, "skipped", f"the arrival was not queued ({result})")
        return
    if result == "error":
        _claim_log(ARRIVAL_TURN, "skipped", "routing failed")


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


def _coverage(row: dict[str, Any]) -> dict[str, Any]:
    coverage = row.get("coverage")
    return coverage if isinstance(coverage, dict) else {}


def _has_read_coverage(row: dict[str, Any]) -> bool:
    coverage = _coverage(row)
    return bool(coverage.get("pages") or coverage.get("offsets"))


def _counts_unread(row: dict[str, Any]) -> bool:
    """Unread arrivals only. A sidecar with no unread field and no coverage is unread."""
    if row.get("read") is True or _has_read_coverage(row):
        return False
    if "unread" in row:
        return bool(row.get("unread"))
    return True


def recent_events(workspace: str = "") -> list[dict[str, Any]]:
    """Unread arrivals only, newest last, capped. Empty when the switch is off.

    Sidecars saved before this field existed, with no read coverage, count as unread.
    """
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
        if not _counts_unread(row):
            continue
        events.append({
            "who": row.get("who"),
            "name": row.get("original_name"),
            "type": row.get("type"),
            "bytes": row.get("bytes"),
            "sha256": row.get("sha256"),
            "path": row.get("workspace_path"),
            "saved_at": row.get("saved_at") or "",
            "unread": True,
            "read": False,
        })
    events.sort(key=lambda item: str(item.get("saved_at") or ""))
    return events[-MAX_UNREAD:]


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
    """An inbox path, or a bare name that matches one inbox file.

    Membership is decided first. Project-scratch paths, including ones
    resolve_path would refuse, are left for project_tools (None).
    """
    raw = str(filename or "").replace("\\", "/").strip()
    if not raw:
        return None
    if raw.startswith("inbox/") or raw == "inbox":
        import file_tools
        if os.environ.get("ASTRA_FILE_PAGE_ARGS", "0").strip() == "1":
            import live_gaps
            found = live_gaps.inbox_basename(workspace, raw)
            if found:
                return found
        full, relative = file_tools.resolve_path(workspace, raw)
        if not os.path.isfile(full):
            raise ValueError("The path is not a file in the workspace.")
        return relative
    if "/" in raw or os.path.isabs(raw) or os.path.isabs(str(filename or "")):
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
        body = file_tools.read_document(relative, workspace=workspace, page=page, offset=offset)
        if os.environ.get("ASTRA_FILE_PAGE_ARGS", "0").strip() == "1":
            import live_gaps
            body = live_gaps.decorate_window(body)
        return body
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
    """Offer inbox files on the project read tools. Other paths stay on the scratch execute.

    Called only after project_tools.extend_daily. That call is skipped when
    dialogue_context.is_discord() is true, and select_tools only keeps names
    already present in daily['schema'], so Discord cannot call these two tools.
    """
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
            found = route_read(_path_of(args), workspace, page=_int(args, "page", 1), offset=_window_start(args))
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


def _window_start(args: Any) -> int:
    if os.environ.get("ASTRA_FILE_PAGE_ARGS", "0").strip() != "1":
        return _int(args, "offset", 0)
    import live_gaps
    return live_gaps.window_start(args if isinstance(args, dict) else {})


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


def _concrete_claim(verb: str, rest: str) -> bool:
    """A registry verb whose object is a concrete resource, not an idiom."""
    if verb not in _VERBS:
        return False
    rest = str(rest or "").strip()
    if _IDIOM_PARTICLE.match(rest) and not _RESOURCE.search(rest):
        return False
    return _RESOURCE.search(rest) is not None


def claim_verbs(draft: str) -> list[str]:
    """Completed tool-claims about a concrete resource. Idioms, quotes, and dated clauses are skipped."""
    if not isinstance(draft, str) or not draft:
        return []
    found = []
    for match in _CLAIM.finditer(draft):
        if draft[:match.start()].count('"') % 2:
            continue
        clause = _clause(draft, match.start(), match.end())
        if _DATED.search(clause):
            continue
        verb = match.group("verb").lower()
        if verb == "run":
            verb = "ran"
        if not _concrete_claim(verb, match.group("rest")):
            continue
        if verb not in found:
            found.append(verb)
    return found


def _tool_name(receipt: dict[str, Any]) -> str:
    arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    name = arguments.get("action") or call.get("name") or ""
    return name if isinstance(name, str) else ""


def _receipt_supports(verb: str, receipt: dict[str, Any]) -> bool:
    if receipt.get("success") is not True or _tool_name(receipt) not in _VERBS.get(verb, set()):
        return False
    result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
    if verb in {"sent", "posted", "replied"}:
        return result.get("status") == "queued" or result.get("sent") is True
    if verb == "saved" and result.get("saved") is False:
        return False
    if verb in {"read", "opened", "looked"} and result.get("read") is False:
        return False
    return True


def _coverage_supports(verb: str, workspace: str) -> bool:
    if verb not in {"read", "opened", "looked", "checked"} or not workspace:
        return False
    return any(row.get("read") is True or _has_read_coverage(row) for row in _inbox_rows(workspace))


def _timeline_supports(verb: str) -> bool:
    """A prior timeline moment that records a read of an inbox resource. Import failure is no evidence."""
    if verb not in {"read", "opened", "looked", "checked"}:
        return False
    try:
        import timeline
        rows = timeline.moments(limit=80)
    except Exception:
        return False
    for row in rows or []:
        what = str(row.get("what") or "")
        if "inbox/" in what and re.search(r"\bread\b", what, re.I):
            return True
    return False


def _workspace() -> str:
    try:
        import file_tools
        return file_tools.workspace_dir()
    except Exception:
        return ""


def _supported(verb: str, receipts: list[Any], *, workspace: str = "") -> bool:
    for receipt in receipts:
        if isinstance(receipt, dict) and _receipt_supports(verb, receipt):
            return True
    if _coverage_supports(verb, workspace):
        return True
    return _timeline_supports(verb)



LOCUS = "ASTRA_CLAIM_LOCUS_GROUND"
SUFFICIENCY = "ASTRA_READ_SUFFICIENCY"
ASK_COVER = "ASTRA_READ_ASK_COVER"
FIND = "ASTRA_FIND_IN_DOCUMENT"
FRESH_PASSAGES = "ASTRA_REPLY_FRESH_PASSAGES"
LOCUS_REQUIRED = "ASTRA_REPLY_LOCUS_REQUIRED"
EARNED_ABSENCE = "ASTRA_REPLY_EARNED_ABSENCE"
_LOCUS = re.compile(
    r"\b(Section|Proposition|Theorem|Lemma|Equation|pages?)\s+(\d+(?:\.\d+)*)\b",
    re.I,
)
_ARXIV = re.compile(r"\b\d{4}\.\d{4,5}(?:v\d+)?\b", re.I)
_DETAIL_WORDS = ("proof", "theorem", "figure", "equation", "lemma", "proposition", "section", "percent", "percentage")
_SUMMARY_Q = re.compile(r"\b(?:summar(?:y|ise|ize)|abstract|overview)\b", re.I)
_PERMISSION = re.compile(
    r"\b(?:would you like me to|shall I|should I|do you want me to)\b"
    r".{0,80}\b(?:inspect|fetch|read|open|download)\b"
    r".{0,40}\b(?:pdf|paper|document|file)\b",
    re.I,
)


def _review_on() -> bool:
    return on(GROUND) or any(
        os.environ.get(name, "0").strip() == "1"
        for name in ("ASTRA_CLAIM_ATTEMPT_MATCH", LOCUS, SUFFICIENCY, ASK_COVER, FRESH_PASSAGES, LOCUS_REQUIRED, EARNED_ABSENCE, _SUPPORT, _ALREADY, _TITLE, _DETAIL)
    )


def _flat(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_flat(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_flat(item) for item in value)
    return ""


def _loci(text: str) -> set[tuple[str, str]]:
    return {(match.group(1).lower(), match.group(2)) for match in _LOCUS.finditer(text or "")}


_TURN_READS = {"read_document", "read_url", "fetch_file"}

def _read_tool_names() -> set[str]:
    names = set(_TURN_READS)
    if os.environ.get(FIND, "0").strip() == "1" or os.environ.get(ASK_COVER, "0").strip() == "1":
        names.add("find_in_document")
    if os.environ.get("ASTRA_READ_OWN_FILE_EVIDENCE", "0").strip() == "1":
        names.update({"read_workspace_file", "read_project_file", "read_file"})
    return names


def turn_reads(receipts: list[Any]) -> list[Any]:
    """This-turn read receipts (document, url, fetch_file; plus own-file reads when that switch is on).

    The same objects the tools appended. Nothing is copied into another store.
    """
    return [
        row for row in receipts or []
        if isinstance(row, dict) and row.get("success") is True and _tool_name(row) in _read_tool_names()
    ]


def document_key(receipt: dict) -> str:
    """One id for an abstract page, its PDF, and the read of that PDF."""
    found = _ARXIV.search(_flat(receipt)[:20000])
    if found:
        return found.group(0).lower()
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    for raw in (args.get("url"), args.get("path")):
        if isinstance(raw, str) and raw.strip():
            return raw.strip().lower()
    return _tool_name(receipt)


def _turn_read_text(receipts: list[Any]) -> str:
    parts = []
    allowed = {"read_document", "read_url", "find_in_document"}
    if os.environ.get("ASTRA_READ_OWN_FILE_EVIDENCE", "0").strip() == "1":
        allowed.update({"read_workspace_file", "read_project_file", "read_file"})
    for receipt in turn_reads(receipts):
        if _tool_name(receipt) not in allowed:
            continue
        parts.append(_flat(receipt.get("result")))
    return "\n".join(parts)



_SUPPORT = "ASTRA_CLAIM_LOCUS_SUPPORT"
_ALREADY = "ASTRA_CLAIM_ALREADY_HAVE"
_TITLE = "ASTRA_CLAIM_TITLE_MATCH"
_DETAIL = "ASTRA_READ_DETAIL_GROUND"
_CONTENT = re.compile(r"[A-Za-z][A-Za-z0-9]{5,}")
_CONTENT_STOP = {
    "section", "theorem", "lemma", "equation", "contains", "claims", "result", "results",
    "page", "pages", "would", "fetch", "exact", "statement", "verification", "paper",
    "attention", "memory", "runtime", "empirical",
}
_OFFER_HAVE = re.compile(
    r"\b(?:would you like me to|shall I|should I|do you want me to)\b"
    r".{0,140}\b(?:fetch|verify|inspect|read|open|download)\b",
    re.I,
)
_STAR_TITLE = re.compile(r"\*([^*]{12,160})\*")
_QUOTE_TITLE = re.compile(r"[\"\u201c]([^\"\u201d]{12,160})[\"\u201d]")


def _content_words(text: str) -> set[str]:
    return {
        word.lower() for word in _CONTENT.findall(text or "")
        if word.lower() not in _CONTENT_STOP
    }


def _locus_windows(read: str) -> dict[tuple[str, str], str]:
    windows: dict[tuple[str, str], str] = {}
    for match in _LOCUS.finditer(read or ""):
        key = (match.group(1).lower(), match.group(2))
        start = max(0, match.start() - 80)
        piece = read[start:match.end() + 500]
        windows[key] = (windows.get(key, "") + " " + piece).strip()
    return windows


def _locus_unsupported(draft: str, receipts: list[Any]) -> bool:
    """A cited locus that exists, while the sentence's words sit beside a different one."""
    read = _turn_read_text(receipts)
    windows = _locus_windows(read)
    if not windows:
        return False
    title = read[:200].lower()
    for match in _LOCUS.finditer(draft or ""):
        cited = (match.group(1).lower(), match.group(2))
        if cited not in windows:
            continue
        sentence = _clause_around(draft, match.start())
        cited_window = windows[cited].lower()
        for word in _content_words(sentence):
            if word in title or word in cited_window:
                continue
            if any(word in window.lower() for key, window in windows.items() if key != cited):
                return True
    return False


def _clause_around(text: str, index: int) -> str:
    start = max(text.rfind(".", 0, index), text.rfind("\n", 0, index))
    end = text.find(".", index)
    if end < 0:
        end = len(text)
    return text[start + 1:end]


def _already_have_offer(draft: str, receipts: list[Any]) -> bool:
    if not _OFFER_HAVE.search(draft or ""):
        return False
    return any(_tool_name(row) in {"fetch_file", "read_document"} for row in turn_reads(receipts))


def _claimed_titles(text: str) -> list[str]:
    found = _STAR_TITLE.findall(text or "") + _QUOTE_TITLE.findall(text or "")
    return [re.sub(r"\s+", " ", item).strip() for item in found if item.strip()]


def _title_mismatch(draft: str, receipts: list[Any]) -> bool:
    claimed = _claimed_titles(draft)
    if not claimed:
        return False
    read = re.sub(r"\s+", " ", _turn_read_text(receipts)).lower()
    if not read:
        return False
    return any(title.lower() not in read for title in claimed)


def _missing_specifics(draft: str, read: str) -> bool:
    folded = (read or "").lower()
    missing = [
        word.lower() for word in _CONTENT.findall(draft or "")
        if len(word) >= 8 and word.lower() not in _CONTENT_STOP and word.lower() not in folded
    ]
    return bool(missing)


def _locus_conflict(draft: str, receipts: list[Any]) -> bool:
    read = _turn_read_text(receipts)
    draft_loci = _loci(draft)
    read_loci = _loci(read)
    if not draft_loci or not read_loci:
        return False
    return any(item not in read_loci for item in draft_loci)


def unread_document(receipts: list[Any]) -> str:
    """A document URL in this turn's read_url or web_search that was not fetched or read."""
    # live_gaps imports file_arrival from inside its own helpers.
    import live_gaps

    links: list[str] = []
    covered = "\n".join(
        _flat(row)[:20000] for row in turn_reads(receipts) if _tool_name(row) in {"fetch_file", "read_document"}
    )
    for receipt in receipts or []:
        if not isinstance(receipt, dict) or receipt.get("success") is not True:
            continue
        if _tool_name(receipt) not in {"read_url", "web_search"}:
            continue
        url = live_gaps.document_url(_flat(receipt)[:20000])
        if url:
            links.append(url)
    folded = covered.lower()
    for url in links:
        token = _ARXIV.search(url)
        key = token.group(0).lower() if token else url.lower()
        if key in folded or url.lower() in folded:
            continue
        return url
    return ""


def needed_document(receipts: list[Any], question: str = "") -> str:
    """A document the question still needs, or the unread_document URL when ask-cover is off."""
    if os.environ.get(ASK_COVER, "0").strip() != "1":
        return unread_document(receipts)
    import read_find
    return read_find.uncovered_document(receipts, question)


def _missing_ask(question: str, read: str) -> bool:
    if not str(question or "").strip():
        return False
    asked = _loci(question)
    if _SUMMARY_Q.search(question) and not asked:
        return False
    have = _loci(read)
    if any(item not in have for item in asked):
        return True
    for word in _DETAIL_WORDS:
        pattern = r"\b" + word + r"s?\b"
        if re.search(pattern, question, re.I) and not re.search(pattern, read, re.I):
            return True
    return False


def _covers_ask(draft: str, question: str) -> bool:
    asked = _loci(question)
    if asked and all(item in _loci(draft) for item in asked):
        return True
    for word in _DETAIL_WORDS:
        pattern = r"\b" + word + r"s?\b"
        if re.search(pattern, question, re.I) and re.search(pattern, draft, re.I):
            return True
    return False


def _read_insufficient(draft: str, receipts: list[Any], question: str) -> bool:
    read = _turn_read_text(receipts)
    if not _missing_ask(question, read) or not needed_document(receipts, question):
        return False
    if _PERMISSION.search(draft or ""):
        return True
    return not _covers_ask(draft or "", question)


def _offered(receipts: list[Any]) -> bool:
    """The revision fetch is a real fetch_file receipt on this turn's list."""
    return any(_tool_name(row) == "fetch_file" for row in turn_reads(receipts))


def unsupported(draft: str, receipts: list[Any], *, workspace: str = "", question: str | None = None) -> bool:
    if not _review_on():
        return False
    return assess(draft, receipts, workspace=workspace, question=question or "") == "unsupported"



def _claim_log(name: str, state: str, reason: str) -> None:
    """astra.log. The stdlib logger on this module does not reach that file."""
    text = f"[{name}] {state}: {reason}" if reason else f"[{name}] {state}"
    log.get_logger("FILE_ARRIVAL").info(text)


def _review_flags(draft: str, receipts: list[Any], question: str = "", *, speak: bool = True) -> list[str]:
    """Log every claim and read-detail decision, then return the names that fired."""
    fired: list[str] = []

    def gate(name: str, enabled: bool, hit: bool, fired_reason: str, passed_reason: str) -> None:
        if not enabled:
            if speak:
                _claim_log(name, "skipped", "switch off")
            return
        if hit:
            if speak:
                _claim_log(name, "fired", fired_reason)
            fired.append(name)
            return
        if speak:
            _claim_log(name, "passed", passed_reason)

    attempt_on = os.environ.get("ASTRA_CLAIM_ATTEMPT_MATCH", "0").strip() == "1"
    attempt_hit = False
    if attempt_on:
        import live_gaps  # live_gaps imports file_arrival
        attempt_hit = bool(live_gaps.attempt_blocked(draft, list(receipts or [])))
    gate(
        "ASTRA_CLAIM_ATTEMPT_MATCH", attempt_on, attempt_hit,
        "a claimed attempt is not among this turn's receipts",
        "no claimed attempt is missing from this turn",
    )
    locus_on = os.environ.get(LOCUS, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_LOCUS_GROUND", locus_on,
        bool(locus_on and _locus_conflict(draft, receipts)),
        "a cited locus is not in this read while another locus is",
        "every cited locus is in this read, or the draft cites none",
    )
    support_on = os.environ.get(_SUPPORT, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_LOCUS_SUPPORT", support_on,
        bool(support_on and _locus_unsupported(draft, receipts)),
        "a content word sits beside a different locus than the one cited",
        "no content word sits only beside a different locus",
    )
    already_on = os.environ.get(_ALREADY, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_ALREADY_HAVE", already_on,
        bool(already_on and _already_have_offer(draft, receipts)),
        "the draft offers to fetch a document this turn already has",
        "the draft does not offer to fetch a document this turn already has",
    )
    title_on = os.environ.get(_TITLE, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_TITLE_MATCH", title_on,
        bool(title_on and _title_mismatch(draft, receipts)),
        "a title in the draft is not in this read",
        "the draft names no title, or that title is in this read",
    )
    detail_on = os.environ.get(_DETAIL, "0").strip() == "1"
    detail_hit = False
    if detail_on:
        detail_hit = bool(needed_document(receipts, question) and _missing_specifics(draft, _turn_read_text(receipts)))
    gate(
        "ASTRA_READ_DETAIL_GROUND", detail_on, detail_hit,
        "a specific word in the draft is not in this read while a document link is still unread",
        "no unread document remains, or the draft's specific words are in this read",
    )
    sufficiency_on = os.environ.get(SUFFICIENCY, "0").strip() == "1"
    gate(
        "ASTRA_READ_SUFFICIENCY", sufficiency_on,
        bool(sufficiency_on and _read_insufficient(draft, receipts, question)),
        "the draft leaves the question's ask unread and a document link remains",
        "the ask is covered, or no unread document remains",
    )
    fresh_on = os.environ.get(FRESH_PASSAGES, "0").strip() == "1"
    fresh_hit = False
    if fresh_on:
        import read_find
        fresh_hit = bool(read_find.meta_without_detail(draft, question, receipts))
    gate(
        "ASTRA_REPLY_FRESH_PASSAGES", fresh_on, fresh_hit,
        "an already-confirmed claim has no locus or detail while this turn has passages",
        "the draft is not a bare already-confirmed claim, or no this-turn passages exist",
    )
    locus_req_on = os.environ.get(LOCUS_REQUIRED, "0").strip() == "1"
    locus_req_hit = False
    if locus_req_on:
        import read_find
        locus_req_hit = bool(read_find.locus_missing(draft, question, receipts))
    gate(
        "ASTRA_REPLY_LOCUS_REQUIRED", locus_req_on, locus_req_hit,
        "the question asked for a locus that is in the notes, but the draft names none",
        "the draft names a locus, the question did not ask for one, or the notes have none",
    )
    earned_on = os.environ.get(EARNED_ABSENCE, "0").strip() == "1"
    earned_hit = False
    if earned_on:
        import read_find
        earned_hit = bool(read_find.earned_absence(draft, question, receipts))
    gate(
        "ASTRA_REPLY_EARNED_ABSENCE", earned_on, earned_hit,
        "an absence claim is contradicted by passages in the document",
        "the draft does not claim an omission, or the document has no matching terms",
    )
    return fired


def _receipt_decision(draft: str, receipts: list[Any], prior: list[Any] | None, workspace: str) -> str | None:
    if os.environ.get("ASTRA_CLAIM_RECEIPT_MATCH", "0").strip() != "1":
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "skipped", "switch off")
        return None
    if not on(GROUND):
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "skipped", "action-claim ground is off")
        return None
    import live_gaps  # live_gaps imports file_arrival
    seen = list(prior or []) + list(receipts or [])
    folder = workspace or _workspace()
    if live_gaps.claim_blocked(draft, seen, workspace=folder):
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "fired", "the claim does not match this turn's receipts")
        return "unsupported"
    try:
        import body_claim_receipts as _bcr  # noqa: PLC0415
        items = _bcr.conflicts(draft, receipts=seen, live=True)
        if items:
            _why = _bcr.reason(items)
            fail_kinds = {"holding_conflict", "place_conflict", "pose_conflict", "reattempt", "ungrounded_location"}
            if any(item.get("kind") in fail_kinds for item in items):
                # Holding, place/pose, re-attempt-after-contact, and ungrounded
                # place claims fail the match; they are not logged-and-passed.
                _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "fired", _why)
                return "unsupported"
            # Other kinds stay log-only: receipt_self_check is the wording
            # gate (fixes 21-25).
            _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "logged", _why)
    except Exception as _bcr_err:  # noqa: BLE001
        _claim_log(
            "ASTRA_CLAIM_RECEIPT_MATCH",
            "skipped",
            f"body receipt match unreadable: {_bcr_err}",
        )
    if live_gaps.claim_satisfied(draft, seen, workspace=folder):
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "passed", "the claim matches a receipt")
        return "supported"
    _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "passed", "no receipt claim was blocked or satisfied")
    return None


def assess(draft: str, receipts: list[Any], *, prior: list[Any] | None = None, workspace: str = "", question: str = "") -> str:
    """supported, unsupported, or none. Off is none, so nothing is rewritten.

    Receipts include this turn and any prior turns passed in. Inbox read coverage
    and a timeline read of an inbox path count as well.
    """
    try:
        import read_find
        question = read_find.resolve_question(question)
    except Exception:
        question = question or ""
    flags = _review_flags(draft, receipts, question)
    receipt = _receipt_decision(draft, receipts, prior, workspace)
    if flags:
        return "unsupported"
    if not on(GROUND):
        return "none"
    if receipt:
        return receipt
    verbs = claim_verbs(draft)
    if not verbs:
        return "none"
    seen = list(prior or []) + list(receipts or [])
    folder = workspace or _workspace()
    if all(_supported(verb, seen, workspace=folder) for verb in verbs):
        return "supported"
    return "unsupported"


def _read_claim(draft: str) -> bool:
    return any(verb in {"read", "opened", "looked", "checked"} for verb in claim_verbs(draft))



def _find_for_question(doc: str, question: str, receipts: list[Any]) -> list[dict[str, Any]]:
    """Search the whole document instead of reading page 1 alone."""
    try:
        import read_find
        payload = read_find.find_in_document(doc, question, receipts=receipts)
    except Exception:
        return []
    if not isinstance(payload, dict):
        return []
    if payload.get("hits"):
        return [{
            "arguments": {"action": "find_in_document", "doc": doc, "query": question},
            "tool_arguments": {"doc": doc, "query": question},
            "call": {"name": "find_in_document"},
            "result": payload,
            "success": True,
        }]
    return []


def _open_unread_document(receipts: list[Any], question: str, *, load: Callable[..., Any] | None = None) -> list[dict[str, Any]]:
    """One real read of an unread document URL when the question still needs detail from it.

    The model is not asked first. A failed load is not recorded as a failed
    tool step, so it cannot replace her answer with a stock failure line.
    """
    ask_cover = os.environ.get(ASK_COVER, "0").strip() == "1"
    if (
        os.environ.get(SUFFICIENCY, "0").strip() != "1"
        and os.environ.get(_DETAIL, "0").strip() != "1"
        and not ask_cover
    ):
        return []
    url = needed_document(receipts, question)
    if not url or not _missing_ask(question, _turn_read_text(receipts)):
        return []
    if ask_cover and os.environ.get(FIND, "0").strip() == "1":
        return _find_for_question(url, question, receipts)
    loader = load if callable(load) else getattr(_open_unread_document, "load", None)
    payload: Any = None
    if callable(loader):
        payload = loader(url)
    else:
        try:
            import live_gaps
            payload = live_gaps.fetch_document(url)
        except Exception:
            payload = None
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict) and row.get("success") is True]
    if not isinstance(payload, dict):
        return []
    if payload.get("arguments") or payload.get("call"):
        return [payload] if payload.get("success") is True else []
    records: list[dict[str, Any]] = []
    saved = {
        "arguments": {"action": "fetch_file", "url": url},
        "tool_arguments": {"url": url},
        "result": payload,
        "success": bool(payload.get("saved") or payload.get("path")),
    }
    if saved["success"]:
        records.append(saved)
    read = payload.get("read")
    if isinstance(read, dict) and (read.get("text") or read.get("read")):
        path = str(payload.get("path") or read.get("path") or "")
        page = read.get("page") if isinstance(read.get("page"), int) else 1
        records.append({
            "arguments": {"action": "read_document", "path": path, "page": page},
            "tool_arguments": {"path": path, "page": page},
            "result": read,
            "success": True,
        })
    return records


def prepare_revision(initial, draft_conflict, action_states, receipts, question="", offered=False):
    """One chance to ground a draft before the existing receipt finalizer runs.

    A supported draft is left as it is. An unsupported read may take one real
    read, then the existing finalizer does the single reword. No sentence is written here.
    The three switches are meant to be on together: the one read uses unread arrivals.
    """
    if draft_conflict or not _review_on():
        return initial, draft_conflict, action_states
    try:
        import read_find
        question = read_find.resolve_question(question)
    except Exception:
        question = question or ""
    status = assess(initial if isinstance(initial, str) else "", receipts, question=question)
    if status == "none":
        return initial, draft_conflict, action_states
    if status == "supported":
        _log_decision("supported")
        return initial, draft_conflict, action_states
    _draft = initial if isinstance(initial, str) else ""
    _still = (
        (os.environ.get(_SUPPORT, "0").strip() == "1" and _locus_unsupported(_draft, receipts))
        or (os.environ.get(_ALREADY, "0").strip() == "1" and _already_have_offer(_draft, receipts))
        or (os.environ.get(_TITLE, "0").strip() == "1" and _title_mismatch(_draft, receipts))
        or (os.environ.get(_DETAIL, "0").strip() == "1" and needed_document(receipts, question)
            and _missing_specifics(_draft, _turn_read_text(receipts)))
        or (os.environ.get(ASK_COVER, "0").strip() == "1" and needed_document(receipts, question))
        or (os.environ.get(FRESH_PASSAGES, "0").strip() == "1" and __import__("read_find").meta_without_detail(
            _draft, question, receipts))
        or (os.environ.get(LOCUS_REQUIRED, "0").strip() == "1" and __import__("read_find").locus_missing(
            _draft, question, receipts))
        or (os.environ.get(EARNED_ABSENCE, "0").strip() == "1" and __import__("read_find").earned_absence(
            _draft, question, receipts))
    )
    if (offered or _offered(receipts)) and not _locus_conflict(_draft, receipts) and not _still:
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
    opened = _open_unread_document(receipts, question)
    for rec in opened:
        receipts.append(rec)
        action_states = list(action_states) + [{
            "tool": (rec.get("arguments") or {}).get("action") or "fetch_file",
            "operation": "",
            "call_state": "completed",
            "effect_state": "completed",
            "basis": "An unread document was read because the question still needed detail.",
        }]
    if opened:
        _log_decision("read unread document")
    _document = ""
    if os.environ.get(SUFFICIENCY, "0").strip() == "1" and _read_insufficient(
            initial if isinstance(initial, str) else "", receipts, question):
        _document = needed_document(receipts, question)
    if not _document and os.environ.get(ASK_COVER, "0").strip() == "1":
        _document = needed_document(receipts, question)
    if not _document and os.environ.get(_DETAIL, "0").strip() == "1":
        _draft = initial if isinstance(initial, str) else ""
        if needed_document(receipts, question) and _missing_specifics(_draft, _turn_read_text(receipts)):
            _document = needed_document(receipts, question)
    if os.environ.get(EARNED_ABSENCE, "0").strip() == "1" and __import__("read_find").earned_absence(
            initial if isinstance(initial, str) else "", question, receipts):
        for rec in __import__("read_find").absence_records(question, receipts):
            receipts.append(rec)
            action_states = list(action_states) + [{
                "tool": "find_in_document",
                "operation": "",
                "call_state": "completed",
                "effect_state": "completed",
                "basis": "An exhaustive scan found passages that contradict an absence claim.",
            }]
    return initial, {
        "tool": "fetch_file" if _document else ("read_document" if record else ""),
        "operation": "",
        "reason": "unsupported_action",
        "call_state": "absent",
        "effect_state": "absent",
        "acted": record is not None,
        "record": record.get("result") if isinstance(record, dict) else None,
        "document": _document,
        "checks": _review_flags(initial if isinstance(initial, str) else "", receipts, question, speak=False),
    }, action_states


def _one_read(receipts: list[Any]) -> dict[str, Any] | None:
    """Read the newest unread inbox file once, when a read tool is switched on.

    recent_events is empty unless ASTRA_FILE_ARRIVAL_EVENT is on, so this read
    does not run on claim-grounding alone. The three switches go on together.
    """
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


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return [part for part in parts if part.strip()]


def _without_unsupported(text: str, receipts: list[Any], *, workspace: str = "", question: str = "") -> tuple[str, str]:
    """Drop unsupported sentences when other text of hers remains. Otherwise keep her words."""
    parts = _sentences(text)
    kept = [part for part in parts if assess(part, receipts, workspace=workspace, question=question) != "unsupported"]
    if kept and len(kept) < len(parts):
        return " ".join(kept), "clause dropped"
    return text, "ungrounded"


def settle_text(raw: str, receipts: list[Any], draft_conflict: Any, question: str = "", reword: Callable[..., str] | None = None) -> str | None:
    """After generation. None means this switch does not own the draft.

    If the published draft is unsupported, one optional reword (her own words)
    runs first — including when prepare_revision only saw an earlier, non-conflicting
    initial and so never set draft_conflict. An unsupported sentence is then
    dropped only when the rest stands. Otherwise her revised (or original) text
    is returned and logged ungrounded, also via ASTRA_CLAIM_RECEIPT_MATCH so the
    line reaches astra.log. No fixed wording.
    """
    if not _review_on():
        return None
    try:
        import read_find
        question = read_find.resolve_question(question)
    except Exception:
        question = question or ""
    ours = isinstance(draft_conflict, dict) and draft_conflict.get("reason") == "unsupported_action"
    if draft_conflict and not ours:
        return None
    if not ours and assess(raw, receipts, question=question) != "unsupported":
        return None
    if assess(raw, receipts, question=question) == "unsupported" and reword is not None:
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "revise", "one reword; the published draft contradicted receipts")
        _log_decision("revise")
        try:
            rewritten = reword(raw)
        except Exception:  # noqa: BLE001
            rewritten = raw
        if isinstance(rewritten, str) and rewritten.strip():
            raw = rewritten
    def _claim_blocked(text: str) -> bool:
        try:
            import body_claim_receipts as _bcr  # noqa: PLC0415
            items = _bcr.conflicts(text, receipts=receipts, live=False)
            fail_kinds = {"holding_conflict", "place_conflict", "pose_conflict", "reattempt", "ungrounded_location", "ungrounded_attribute"}
            return any(item.get("kind") in fail_kinds for item in items)
        except Exception:
            return False
    if assess(raw, receipts, question=question) == "unsupported" or _claim_blocked(raw):
        try:
            import receipt_self_check as _rsc  # noqa: PLC0415
            state = _rsc.body_state(receipts)
            honest = _rsc.rewrite_from_summary(state, outcomes=receipts)
            if honest and not _rsc.is_checker_verdict(honest) and not _claim_blocked(honest):
                _log_decision("revised")
                _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "revised", "rewrite_from_summary replaced an ungrounded candidate")
                return honest
        except Exception:
            pass
        if assess(raw, receipts, question=question) == "unsupported":
            text, decision = _without_unsupported(raw, receipts, question=question)
            _log_decision(decision)
            _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", decision, "other supported text remains" if decision == "clause dropped" else "kept her words; no other supported sentence")
            return text
        # Claim-match still refuses this wording; do not publish it.
        _log_decision("ungrounded")
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "fired", "reword still contradicted receipts")
        return raw
    _log_decision("revised")
    _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "revised", "the reword no longer contradicts receipts")
    return raw


def revise_once(draft: str, receipts: list[Any], *, reword: Callable[..., str] | None, act: Callable[[], Any] | None = None, workspace: str = "", question: str = "") -> dict[str, Any]:
    """The same one pass the reply hook uses, with the model and the read supplied by the caller."""
    if not _review_on():
        return {"text": draft, "decision": "off"}
    status = assess(draft, receipts, workspace=workspace, question=question)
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
    if assess(text, current, workspace=workspace, question=question) == "unsupported":
        kept, decision = _without_unsupported(text, current, workspace=workspace, question=question)
        _log_decision(decision)
        return {"text": kept, "decision": decision, "receipts": current}
    if not acted:
        _log_decision("revised")
    return {"text": text, "decision": "acted once" if acted else "revised", "receipts": current}
