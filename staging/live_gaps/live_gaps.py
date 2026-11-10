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
CRITERION = "ASTRA_CLAIM_CRITERION"

_DOC_URL = re.compile(r"https?://\S+\.(?:pdf|docx)\b", re.I)
_DEVIATE = re.compile(
    r"deviate by less than\s+(?P<tol>\d+(?:\.\d+)?)\s+from\s+~?\s*(?P<target>\d+(?:\.\d+)?)",
    re.I,
)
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


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def window_start(args: dict[str, Any] | None) -> int:
    """offset, else start, else chars. Missing keys are not zero."""
    if not isinstance(args, dict):
        return 0
    if not on(PAGE):
        try:
            return int(args.get("offset") or 0)
        except (TypeError, ValueError):
            return 0
    for key in ("offset", "start", "chars"):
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
    if not on(CRITERION):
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


def _measured_value(measurements: dict[str, Any], target: float) -> float | None:
    values = []
    for name, value in measurements.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if str(name).lower() in {"n", "n_points", "order", "seed"}:
            continue
        values.append(float(value))
    if not values:
        return None
    return min(values, key=lambda item: abs(item - target))


def judge_claim(claim_text: str, measurements: dict[str, Any]) -> str | None:
    criterion = deviate_criterion(claim_text)
    if criterion is None or not isinstance(measurements, dict):
        return None
    value = _measured_value(measurements, float(criterion["target"]))
    if value is None:
        return None
    ok = abs(value - float(criterion["target"])) < float(criterion["tolerance"])
    return "supported" if ok else "refuted"


def criterion_prompt(claim: dict[str, Any]) -> str:
    """A fact about her criterion. migrate_claim does not invent a target."""
    if not on(CRITERION) or not isinstance(claim, dict):
        return ""
    import learning_progress
    found = deviate_criterion(str(claim.get("text") or ""))
    if found and (not isinstance(claim.get("criterion"), dict) or claim["criterion"].get("status") != "stated"):
        claim["criterion"] = found
    learning_progress.migrate_claim(claim)
    criterion = claim.get("criterion") if isinstance(claim.get("criterion"), dict) else {}
    if criterion.get("status") == "stated":
        return (
            f"{claim.get('id') or 'claim'} criterion {criterion.get('relation')} "
            f"target={criterion.get('target')} tol={criterion.get('tolerance')}."
        )
    return learning_progress.criterion_fact(claim)


def tick_lines(lines: list[str], verdict: str | None) -> list[str]:
    """Mark the first open VERIFY step when the measurement met her criterion."""
    if not on(CRITERION) or verdict != "supported":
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
    if on(CRITERION) and verdict == "supported":
        return "SUCCESS: VERIFIED"
    return ""


def _doc_url(text: str) -> str:
    match = _DOC_URL.search(str(text or ""))
    return match.group(0) if match else ""


def fetch_document(url: str, **kwargs: Any) -> dict[str, Any] | None:
    """fetch_file, then read_document when read is on. None when fetch is off or this is not a document URL."""
    if not on(FETCH):
        return None
    target = _doc_url(url) or (url if str(url).lower().split("?")[0].endswith((".pdf", ".docx")) else "")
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
    ctype = str(result.get("content_type") or "").lower()
    if "pdf" not in ctype and "wordprocessingml" not in ctype and not _doc_url(url):
        return None
    return fetch_document(url, **kwargs)


def research_fetch(payload: str, **kwargs: Any) -> dict[str, Any] | None:
    if not on(RESEARCH_FETCH):
        return None
    return fetch_document(str(payload or ""), **kwargs)
