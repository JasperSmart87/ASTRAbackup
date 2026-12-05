"""Paging, document fetch, and one settle criterion. Switches default off.

No sentence is written for her. Facts stay facts.
"""

from __future__ import annotations

import os
import re
from typing import Any

PAGE = "ASTRA_FILE_PAGE_ARGS"
MATCH = "ASTRA_CLAIM_RECEIPT_MATCH"
URL_FETCH = "ASTRA_FILE_URL_FETCH"
RESEARCH_FETCH = "ASTRA_FILE_RESEARCH_FETCH"
FETCH = "ASTRA_FILE_FETCH"
READ = "ASTRA_FILE_READ"
DEVIATE = "ASTRA_CLAIM_CRITERION_DEVIATE"
INTENT = "ASTRA_FILE_INTENT_WIDE"
ATTEMPT = "ASTRA_CLAIM_ATTEMPT_MATCH"

_DOC_SUFFIX = re.compile(r"https?://\S+\.(?:pdf|docx)\b", re.I)
# arxiv.org and export.arxiv.org are the document hosts that serve /pdf/<id> with no file suffix.
_ARXIV_PDF = re.compile(
    r"https?://(?:export\.arxiv\.org|arxiv\.org)/pdf/\d{4}\.\d{4,5}(?:v\d+)?\b",
    re.I,
)
_ANY_URL = re.compile(r"https?://\S+", re.I)
_DEVIATE = re.compile(
    r"deviate by less than\s+(?P<tol>\d+(?:\.\d+)?)\s+from\b.{0,80}?\(?~?\s*(?P<target>\d+(?:\.\d+)?)",
    re.I,
)
_DRIFT = re.compile(r"^drift_from_[\d.]+$", re.I)
_FETCHED_PDF = re.compile(
    r"\bI(?:['’]ve| have)\s+(?:already\s+)?(?:fetched|downloaded)\b[\s\S]{0,80}\bpdf\b",
    re.I,
)
_READ_PDF = re.compile(
    r"\bI(?:['’]ve| have)\s+(?:already\s+)?read\b[\s\S]{0,80}\bpdf\b",
    re.I,
)
_REMAINING = re.compile(
    r"\bremaining portion\b|\bpage\s+2\b|\brest of the (?:file|document|docx|pdf)\b",
    re.I,
)
_VERIFY_STEP = re.compile(
    r"^(\s*)\[\s*\](\s*(?:Step\s*\d+\s*[:.)-]\s*)?VERIFY\b.*)$",
    re.I,
)
_FETCH_INTENT = re.compile(r"\b(?:download|fetch)\b", re.I)
_DOC_INTENT = re.compile(r"\b(?:pdfs?|docx|documents?|papers?)\b", re.I)
_ATTEMPT_CLAIM = re.compile(
    r"\b(?:tried|attempt(?:ed|s)?|failed)\b[\s\S]{0,180}\b(?:fetch(?:ed|ing)?|download(?:ed|ing)?|read)\b[\s\S]{0,80}\b(?:pdf|docx|document|paper|arxiv)\b"
    r"|"
    r"\b(?:fetch(?:ed|ing)?|download(?:ed|ing)?|read)\b[\s\S]{0,80}\b(?:pdf|docx|document|paper|arxiv)\b[\s\S]{0,80}\b(?:tried|attempt(?:ed|s)?|failed)\b",
    re.I,
)
_ATTEMPT_TOOLS = {"fetch_file", "read_url"}


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def window_start(args: dict[str, Any] | None) -> int:
    """offset, else start. chars is a length and is never a start offset."""
    if not isinstance(args, dict):
        return 0
    if not on(PAGE):
        try:
            return int(args.get("offset") or 0)
        except (TypeError, ValueError):
            return 0
    for key in ("offset", "start"):
        if key not in args or args.get(key) in (None, ""):
            continue
        try:
            return int(args[key])
        except (TypeError, ValueError):
            continue
    return 0


def decorate_window(body: dict[str, Any]) -> dict[str, Any]:
    if not on(PAGE) or not isinstance(body, dict):
        return body
    if "next_offset" not in body and "offset" not in body:
        return body
    nxt = body.get("next_offset")
    body["next_start"] = nxt
    body["eof"] = nxt is None
    body["remaining"] = nxt is not None
    return body


def inbox_basename(workspace: str, raw: str) -> str | None:
    """inbox/<file> that is not a real path, when that basename is one inbox file."""
    if not on(PAGE):
        return None
    text = str(raw or "").replace("\\", "/")
    if not text.startswith("inbox/"):
        return None
    rest = text[len("inbox/"):]
    if not rest or "/" in rest:
        return None
    import file_tools
    try:
        full, relative = file_tools.resolve_path(workspace, text)
    except ValueError:
        return None
    if os.path.isfile(full):
        return relative
    import file_arrival
    hits = file_arrival._bare_hits(workspace, rest)
    if len(hits) == 1:
        return str(hits[0].get("workspace_path") or "")
    if len(hits) > 1:
        raise ValueError("That name matches more than one inbox file.")
    return None


def _tool(receipt: dict[str, Any]) -> str:
    arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    name = arguments.get("action") or call.get("name") or ""
    return name if isinstance(name, str) else ""


def _fetched_pdf(receipts: list[Any]) -> bool:
    for receipt in receipts:
        if not isinstance(receipt, dict) or receipt.get("success") is not True:
            continue
        if _tool(receipt) != "fetch_file":
            continue
        result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
        if result.get("saved") and str(result.get("type") or "") == "pdf":
            return True
    return False


def _coverage_offsets(workspace: str) -> list[int]:
    if not workspace:
        return []
    import file_arrival
    found = []
    for row in file_arrival._inbox_rows(workspace):
        coverage = row.get("coverage") if isinstance(row.get("coverage"), dict) else {}
        for offset in coverage.get("offsets") or []:
            try:
                found.append(int(offset))
            except (TypeError, ValueError):
                continue
    return found


def claim_satisfied(draft: str, receipts: list[Any], *, workspace: str = "") -> bool:
    """The extra wording is present and the matching receipt or coverage is too."""
    if not on(MATCH) or not isinstance(draft, str):
        return False
    if (_FETCHED_PDF.search(draft) or (_READ_PDF.search(draft) and re.search(r"\bfetch", draft, re.I))) and _fetched_pdf(receipts):
        return True
    if _REMAINING.search(draft) and any(offset > 0 for offset in _coverage_offsets(workspace)):
        return True
    return False


def wide_file_intent(text: str) -> bool:
    """A document URL, or download/fetch wording together with a document word."""
    if not on(INTENT):
        return False
    raw = str(text or "")
    if document_url(raw):
        return True
    return bool(_FETCH_INTENT.search(raw) and _DOC_INTENT.search(raw))


def _attempt_names(receipt: dict[str, Any]) -> list[str]:
    arguments = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    function = call.get("function") if isinstance(call.get("function"), dict) else {}
    found = []
    for value in (
        arguments.get("action"),
        call.get("name"),
        function.get("name"),
        receipt.get("name"),
        receipt.get("tool"),
    ):
        if isinstance(value, str) and value:
            found.append(value)
    return found


def attempt_called(receipts: list[Any]) -> bool:
    """A fetch_file or read_url call on this turn, successful or not. A fallthrough is one of those calls."""
    for receipt in receipts or []:
        if isinstance(receipt, dict) and any(name in _ATTEMPT_TOOLS for name in _attempt_names(receipt)):
            return True
    return False


def attempt_blocked(draft: str, receipts: list[Any]) -> bool:
    """An attempted or failed fetch, download, or read with no matching call on this turn."""
    if not on(ATTEMPT) or not isinstance(draft, str):
        return False
    if not _ATTEMPT_CLAIM.search(draft):
        return False
    return not attempt_called(receipts)


def claim_blocked(draft: str, receipts: list[Any], *, workspace: str = "") -> bool:
    """True when this wording needs a receipt the turn does not have."""
    if not on(MATCH) or not isinstance(draft, str):
        return False
    if _FETCHED_PDF.search(draft) or (_READ_PDF.search(draft) and re.search(r"\bfetch", draft, re.I)):
        if not _fetched_pdf(receipts):
            return True
    if _REMAINING.search(draft):
        if not any(offset > 0 for offset in _coverage_offsets(workspace)):
            return True
    return False


def deviate_criterion(text: str) -> dict[str, Any] | None:
    """One abs_delta_lt from 'deviate by less than X from Y'. Other numbers stay out of it."""
    if not on(DEVIATE):
        return None
    match = _DEVIATE.search(str(text or ""))
    if not match:
        return None
    return {
        "status": "stated",
        "quantity": "value",
        "relation": "abs_delta_lt",
        "target": float(match.group("target")),
        "tolerance": float(match.group("tol")),
    }


def _raw_values(measurements: dict[str, Any]) -> list[float]:
    values = []
    for name, value in measurements.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if str(name).lower() in {"n", "n_points", "order", "seed"}:
            continue
        if _DRIFT.match(str(name)):
            continue
        values.append(float(value))
    return values


def _drift_values(measurements: dict[str, Any]) -> list[float]:
    values = []
    for name, value in measurements.items():
        if _DRIFT.match(str(name)) and isinstance(value, (int, float)) and not isinstance(value, bool):
            values.append(float(value))
    return values


def judge_claim(claim_text: str, measurements: dict[str, Any]) -> str | None:
    criterion = deviate_criterion(claim_text)
    if criterion is None or not isinstance(measurements, dict):
        return None
    target = float(criterion["target"])
    tolerance = float(criterion["tolerance"])
    raw = _raw_values(measurements)
    if raw:
        value = min(raw, key=lambda item: abs(item - target))
        ok = abs(value - target) < tolerance
    else:
        drifts = _drift_values(measurements)
        if not drifts:
            return None
        ok = drifts[0] < tolerance
    return "supported" if ok else "refuted"


def criterion_prompt(claim: dict[str, Any]) -> str:
    """A fact copied from her words. The claim dict is not changed."""
    if not on(DEVIATE) or not isinstance(claim, dict):
        return ""
    found = deviate_criterion(str(claim.get("text") or ""))
    if not found:
        return ""
    return (
        f"{claim.get('id') or 'claim'} criterion {found['relation']} "
        f"target={found['target']} tol={found['tolerance']}."
    )


def tick_lines(lines: list[str], verdict: str | None) -> list[str]:
    """Mark the first open VERIFY step when the measurement met her criterion."""
    if not on(DEVIATE) or verdict != "supported":
        return list(lines)
    out = []
    done = False
    for line in lines:
        match = _VERIFY_STEP.match(line)
        if match and not done:
            out.append(f"{match.group(1)}[x]{match.group(2)}")
            done = True
        else:
            out.append(line)
    return out


def tick_project(project: dict[str, Any] | None, verdict: str | None) -> dict[str, Any] | None:
    if not isinstance(project, dict):
        return project
    for key in ("roadmap", "plan", "steps"):
        value = project.get(key)
        if isinstance(value, str) and "[ ]" in value:
            project[key] = "\n".join(tick_lines(value.splitlines(), verdict))
            return project
        if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            project[key] = tick_lines(value, verdict)
            return project
    return project


def verify_protocol(verdict: str | None) -> str:
    if on(DEVIATE) and verdict == "supported":
        return "\nSUCCESS: VERIFIED"
    return ""


def document_url(text: str, content_type: str = "") -> str:
    """A pdf/docx URL, an arXiv /pdf/<id> link, or any URL when the type is already a document."""
    raw = str(text or "").strip()
    ctype = str(content_type or "").lower()
    if "pdf" in ctype or "wordprocessingml" in ctype:
        match = _ANY_URL.search(raw)
        return match.group(0).rstrip(").,") if match else raw
    for pattern in (_DOC_SUFFIX, _ARXIV_PDF):
        match = pattern.search(raw)
        if match:
            return match.group(0).rstrip(").,")
    return ""


def fetch_document(url: str, **kwargs: Any) -> dict[str, Any] | None:
    """fetch_file, then read_document when read is on. None when fetch is off or this is not a document URL."""
    if not on(FETCH):
        return None
    ctype = str(kwargs.pop("content_type", "") or "")
    target = document_url(url, ctype)
    if not target:
        return None
    import file_tools
    saved = file_tools.fetch_file(target, **kwargs)
    if not isinstance(saved, dict) or not saved.get("saved"):
        return saved if isinstance(saved, dict) else None
    if on(READ):
        workspace = kwargs.get("workspace") or ""
        if not workspace:
            try:
                workspace = file_tools.workspace_dir()
            except Exception:
                workspace = ""
        if workspace:
            try:
                saved["read"] = file_tools.read_document(saved["path"], workspace=workspace, page=1)
            except Exception as exc:
                saved["read"] = {"read": False, "fact": str(exc)[:180]}
    return saved


def from_unsupported(result: dict[str, Any], url: str, **kwargs: Any) -> dict[str, Any] | None:
    if not on(URL_FETCH) or not isinstance(result, dict):
        return None
    if result.get("status") != "unsupported_content":
        return None
    ctype = str(result.get("content_type") or "")
    target = document_url(url, ctype)
    if not target:
        return None
    return fetch_document(target, content_type=ctype, **kwargs)


def research_fetch(payload: str, **kwargs: Any) -> dict[str, Any] | None:
    if not on(RESEARCH_FETCH):
        return None
    return fetch_document(str(payload or ""), **kwargs)
