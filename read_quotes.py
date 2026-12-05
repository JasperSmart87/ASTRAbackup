"""Passages taken from this turn's read receipts.

The quotes are a view of those same receipt objects. Nothing is written to a
second file, and nothing spends another research step.
"""

from __future__ import annotations

import os
import re
from typing import Any

import log

QUOTE_FIRST = "ASTRA_READ_QUOTE_FIRST"
NO_BLANK = "ASTRA_NO_BLANK_REPLY"
QUOTE_FIND_HITS = "ASTRA_QUOTE_FIND_HITS"
TURN_SCOPE = "ASTRA_QUOTE_TURN_SCOPE"

_READS = {"read_document", "read_url", "fetch_file"}
if os.environ.get("ASTRA_FIND_IN_DOCUMENT", "0").strip() == "1":
    _READS = _READS | {"find_in_document"}
_ARXIV = re.compile(r"\b\d{4}\.\d{4,5}(?:v\d+)?\b", re.I)
_HEADING = re.compile(r"(?:^|\n)[ \t]*(\d+(?:\.\d+)+)[ \t]+([A-Za-z][^\n]{2,90})")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9']{4,}")
_ASK = re.compile(
    r"\b(?:section|theorem|lemma|equation|proposition|defined|definition|page|pages)\b",
    re.I,
)
_STOP = {
    "about", "above", "after", "again", "being", "could", "document", "every",
    "exactly", "first", "from", "have", "paper", "please", "section", "should",
    "their", "there", "these", "those", "through", "where", "which", "while",
    "would", "pages", "page",
}
_LIMIT = 700
_QUOTES = 3


def _quote_log(state: str, reason: str = "") -> None:
    """astra.log. This module has no other logger."""
    text = f"[ASTRA_READ_QUOTE_FIRST] {state}: {reason}" if reason else f"[ASTRA_READ_QUOTE_FIRST] {state}"
    log.get_logger("READ_QUOTES").info(text)


def keep_answer(previous: Any, revised: Any) -> Any:
    """A revision that comes back empty does not replace the answer she already had."""
    if str(revised or "").strip():
        return revised
    if str(previous or "").strip():
        return previous
    return revised if revised is not None else ""


def release_text(text: Any, previous: Any, enabled: bool) -> Any:
    """An empty completed reply keeps the previous non-empty answer when the switch is on."""
    if enabled and not str(text or "").strip() and str(previous or "").strip():
        return previous
    return text


def blank_log(conflict: Any) -> str:
    """Names the check that flagged the draft. This line is for the log, not for her to say."""
    named = "unnamed"
    if isinstance(conflict, dict):
        checks = conflict.get("checks")
        if isinstance(checks, list) and checks:
            named = ", ".join(str(item) for item in checks)
        elif conflict.get("reason"):
            named = str(conflict.get("reason"))
    return f"[ASTRA_NO_BLANK_REPLY] kept her reply; flagged {named}"


def notes(question: str, receipts: list[Any]) -> dict[str, Any] | None:
    """Exact passages from this turn's reads, or None when the switch is off or nothing was read.

    Each passage's section number is the numbered heading above that passage in the
    read text. It is not taken from the question.

    When a document id has paged read_document or fetch_file text, abs/HTML
    read_url receipts for that same id are not mixed into the passage view.
    """
    if os.environ.get(QUOTE_FIRST, "0").strip() != "1":
        _quote_log("skipped", "switch off")
        return None
    question = str(question or "").strip()
    if not question:
        _quote_log("skipped", "no question")
        return None
    grouped: dict[str, list[dict[str, Any]]] = {}
    latest: dict[str, int] = {}
    strays: list[str] = []
    for index, receipt in enumerate(receipts or []):
        if not _is_read(receipt):
            continue
        key, stray = _document_key(receipt)
        if stray and stray not in strays:
            strays.append(stray)
        tool = _tool(receipt)
        if os.environ.get(QUOTE_FIND_HITS, "0").strip() == "1" and tool == "find_in_document":
            hits = _find_hit_pages(receipt, index)
            if hits:
                grouped.setdefault(key, []).extend(hits)
                latest[key] = index
                continue
        text = _text(receipt)
        if not text.strip():
            continue
        grouped.setdefault(key, []).append({
            "page": _page(receipt),
            "text": text,
            "index": index,
            "tool": tool,
        })
        latest[key] = index
    if not grouped:
        _quote_log("skipped", "no this-turn read text")
        _scope_log("skipped", "no this-turn read text")
        return None
    _log_turn_scope(strays)
    for key, pages in list(grouped.items()):
        grouped[key] = _prefer_paged_reads(pages)
    documents = []
    for key, pages in grouped.items():
        pages.sort(key=lambda item: (
            item["page"] is None,
            item["page"] if isinstance(item["page"], int) else 0,
            item["index"],
        ))
        full, spans = _join(pages)
        if not _about(question, full):
            continue
        item = _document_notes(key, question, full, spans, pages)
        item["_order"] = latest[key]
        documents.append(item)
    if not documents:
        _quote_log("skipped", "no read was about the question")
        return None
    documents.sort(key=lambda item: item.pop("_order"), reverse=True)
    bits = []
    for item in documents:
        sections = [str(q.get("section") or "?") for q in item.get("quotes") or []]
        bits.append(
            f"{item['document']} pages={item['pages_read']} "
            f"sections={sections or ['none']} "
            f"no_supporting_passage={item.get('no_supporting_passage')}"
        )
    _quote_log("fired", "; ".join(bits))
    return {"documents": documents}


def _tool(receipt: dict) -> str:
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    name = args.get("action") or call.get("name") or ""
    return name if isinstance(name, str) else ""


def _prefer_paged_reads(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop abs/HTML read_url pages when a paged document read of the same id exists."""
    paged = [
        page for page in pages
        if page.get("tool") in {"read_document", "fetch_file", "find_in_document"}
        and isinstance(page.get("page"), int)
    ]
    return paged or pages



def _find_hit_pages(receipt: dict, index: int) -> list[dict[str, Any]]:
    """One notes page per find_in_document passage, with its page and heading."""
    result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
    rows: list[dict[str, Any]] = []
    for hit in result.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        text = str(hit.get("text") or "").strip()
        if not text:
            continue
        page = hit.get("page")
        try:
            page = int(page) if page not in (None, "") else None
        except (TypeError, ValueError):
            page = None
        heading = str(hit.get("heading") or "").strip()
        number = ""
        match = re.match(r"(\d+(?:\.\d+)+)", heading)
        if match:
            number = match.group(1)
        rows.append({
            "page": page,
            "text": text,
            "index": index,
            "tool": "find_in_document",
            "heading": heading or None,
            "section": number or None,
        })
    return rows


def _document_notes(key: str, question: str, full: str, spans: list[tuple[int, int, int | None]], pages: list[dict[str, Any]]) -> dict[str, Any]:
    words = _words(question)
    found = []
    cursor = 0
    for page in pages:
        if page.get("tool") != "find_in_document" or not page.get("text"):
            continue
        piece = str(page["text"])
        distinct = sum(1 for word in words if word in piece.lower()) if words else 1
        need = 1
        if words and distinct < need:
            continue
        found.append({
            "page": page.get("page") if isinstance(page.get("page"), int) else None,
            "section": page.get("section") or None,
            "heading": page.get("heading") or None,
            "text": piece,
            "_at": cursor,
            "_score": sum(piece.lower().count(word) for word in words) + (4 if page.get("section") else 0),
        })
        cursor += len(piece)
    for start, number, heading, body in _sections(full):
        if not words:
            break
        piece = _best(body, words)
        distinct = sum(1 for word in words if word in piece.lower())
        need = 2 if len(words) >= 2 else 1
        if not piece or distinct < need:
            continue
        if piece not in full:
            continue
        at = start + body.find(piece)
        found.append({
            "page": _page_at(spans, at),
            "section": number or None,
            "heading": heading or None,
            "text": piece,
            "_at": at,
            "_score": sum(piece.lower().count(word) for word in words),
        })
    found.sort(key=lambda item: (-item["_score"], item["_at"]))
    chosen = found[:_QUOTES]
    # Keep the first find_in_document hit (the ranker's top passage) in the notes.
    if os.environ.get("ASTRA_QUOTE_TOP_HIT", "0").strip() == "1":
        top = next((page for page in pages if page.get("tool") == "find_in_document" and page.get("text")), None)
        if top:
            already = any(
                item.get("text") == top["text"] and item.get("page") == top.get("page")
                for item in chosen
            )
            if already:
                import read_find as _rf_top
                _rf_top.log_state("ASTRA_QUOTE_TOP_HIT", "passed", "the top find hit is already in the notes")
            else:
                piece = str(top["text"])
                chosen = [{
                    "page": top.get("page") if isinstance(top.get("page"), int) else None,
                    "section": top.get("section") or None,
                    "heading": top.get("heading") or None,
                    "text": piece,
                    "_at": -1,
                    "_score": 10_000,
                }] + chosen[: max(0, _QUOTES - 1)]
                import read_find as _rf_top
                _rf_top.log_state("ASTRA_QUOTE_TOP_HIT", "fired", "inserted the top find hit into the notes")
        else:
            import read_find as _rf_top
            _rf_top.log_state("ASTRA_QUOTE_TOP_HIT", "skipped", "no find hit in this turn")
    if os.environ.get("ASTRA_FIND_EXPAND", "0").strip() == "1":
        import read_find as _rf_exp
        ask = _rf_exp.current_question(question)
        added = 0
        for page in pages:
            if page.get("tool") != "find_in_document" or not page.get("text"):
                continue
            overlap = _rf_exp._question_overlap(page.get("text") or "", ask, ask)
            already = any(
                item.get("text") == page.get("text") and item.get("page") == page.get("page")
                for item in chosen
            )
            if already or overlap < 3:
                continue
            chosen = [{
                "page": page.get("page") if isinstance(page.get("page"), int) else None,
                "section": page.get("section") or None,
                "heading": page.get("heading") or None,
                "text": str(page["text"]),
                "_at": -1,
                "_score": 9_000 + overlap,
            }] + chosen
            added += 1
        if added:
            chosen = chosen[: max(_QUOTES, added)]
            _rf_exp.log_state("ASTRA_FIND_EXPAND", "fired", f"{added} question-matching find hit(s) added to the notes")
        elif any(page.get("tool") == "find_in_document" for page in pages):
            _rf_exp.log_state("ASTRA_FIND_EXPAND", "passed", "question-matching find hits are already in the notes")
        else:
            _rf_exp.log_state("ASTRA_FIND_EXPAND", "skipped", "no find hit in this turn")
    # If the question names epsilon (or similar) and a passage contains it, keep that passage.
    import read_find as _rf_keep
    terms = _rf_keep.ask_terms(question)
    if terms.get("marks"):
        have = any("ε" in _rf_keep.normalize_text(item.get("text") or "") for item in chosen)
        if not have:
            for item in found:
                if "ε" in _rf_keep.normalize_text(item.get("text") or ""):
                    chosen = (chosen[:-1] + [item]) if chosen else [item]
                    break
    chosen.sort(key=lambda item: item["_at"])
    for item in chosen:
        item.pop("_at", None)
        item.pop("_score", None)
    missing = [word for word in words if not re.search(rf"\b{re.escape(word)}\b", full, re.I)]
    return {
        "document": key,
        "pages_read": [page["page"] for page in pages if isinstance(page["page"], int)],
        "quotes": chosen,
        "no_supporting_passage": not chosen,
        "not_in_this_read": missing[:12],
    }


def _sections(full: str) -> list[tuple[int, str, str, str]]:
    if os.environ.get("ASTRA_READ_HEADING_COLUMNS", "0").strip() == "1":
        import read_find
        columns = read_find.heading_sections(full or "", log=True)
        if columns:
            return columns
        return [(0, "", "", full)]
    matches = list(_HEADING.finditer(full or ""))
    if not matches:
        return [(0, "", "", full)]
    sections = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(full)
        number = match.group(1)
        title = " ".join(match.group(2).split())
        sections.append((match.start(), number, f"{number} {title}", full[match.start():end]))
    return sections


def _best(text: str, words: list[str]) -> str:
    if not text.strip():
        return ""
    if len(text) <= _LIMIT:
        return text.strip()
    best_at = 0
    best_score = -1
    for start in range(0, max(1, len(text) - 40), 100):
        chunk = text[start:start + _LIMIT].lower()
        score = sum(chunk.count(word) for word in words)
        if score > best_score:
            best_score = score
            best_at = start
    return text[best_at:best_at + _LIMIT].strip()


def _join(pages: list[dict[str, Any]]) -> tuple[str, list[tuple[int, int, int | None]]]:
    chunks = []
    spans = []
    cursor = 0
    for index, page in enumerate(pages):
        if index:
            cursor += 1
        text = str(page["text"])
        start = cursor
        chunks.append(text)
        cursor += len(text)
        spans.append((start, cursor, page["page"] if isinstance(page["page"], int) else None))
    return "\n".join(chunks), spans


def _page_at(spans: list[tuple[int, int, int | None]], offset: int) -> int | None:
    for start, end, page in spans:
        if start <= offset < end:
            return page
    return spans[-1][2] if spans else None


def _about(question: str, full: str) -> bool:
    if _ASK.search(question):
        return True
    folded = full.lower()
    return any(re.search(rf"\b{re.escape(word)}\b", folded) for word in _words(question))


def _words(question: str) -> list[str]:
    seen = []
    for word in _WORD.findall(question or ""):
        token = word.lower()
        if token in _STOP or token in seen:
            continue
        seen.append(token)
    return seen


def _read_names() -> set[str]:
    names = {"read_document", "read_url", "fetch_file"}
    if (
        os.environ.get("ASTRA_FIND_IN_DOCUMENT", "0").strip() == "1"
        or os.environ.get(QUOTE_FIND_HITS, "0").strip() == "1"
    ):
        names.add("find_in_document")
    # ASTRA_READ_OWN_FILE_EVIDENCE: a this-turn workspace, project or
    # native file read counts as read text, the same way a document does.
    if os.environ.get("ASTRA_READ_OWN_FILE_EVIDENCE", "0").strip() == "1":
        names.update({"read_workspace_file", "read_project_file", "read_file"})
    return names


def _is_read(receipt: Any) -> bool:
    if not isinstance(receipt, dict) or receipt.get("success") is not True:
        return False
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    return (args.get("action") or call.get("name")) in _read_names()


def _text(receipt: dict) -> str:
    result = receipt.get("result")
    if isinstance(result, dict):
        for key in ("text", "content", "body"):
            if isinstance(result.get(key), str) and result[key].strip():
                return result[key]
    if isinstance(result, str):
        return result
    return ""


def _page(receipt: dict) -> int | None:
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
    for source in (result, args):
        if source.get("page") in (None, ""):
            continue
        try:
            return int(source["page"])
        except (TypeError, ValueError):
            continue
    return None


def _locator(receipt: dict) -> str:
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    for raw in (
        args.get("path"), args.get("url"), args.get("doc"),
        result.get("path"), result.get("url"),
        call.get("path"), call.get("url"),
    ):
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return ""


def _scope_on() -> bool:
    return os.environ.get(TURN_SCOPE, "0").strip() == "1"


def _scope_log(state: str, reason: str = "") -> None:
    if not _scope_on() and state != "skipped":
        return
    text = f"[{TURN_SCOPE}] {state}: {reason}" if reason else f"[{TURN_SCOPE}] {state}"
    log.get_logger("READ_QUOTES").info(text)


def _log_turn_scope(strays: list[str]) -> None:
    if not _scope_on():
        _scope_log("skipped", "switch off")
        return
    if strays:
        _scope_log(
            "fired",
            "kept this turn's read locator; ignored body-only arXiv id(s): " + ", ".join(strays),
        )
        return
    _scope_log("passed", "every note document is keyed from this turn's read locator")


def _document_key(receipt: dict) -> tuple[str, str | None]:
    """Key this turn's read by its locator (path, url, or doc), not by ids found only in the body.

    A bibliography cite such as 2005.14165 must not become a separate document in the notes.
    When ASTRA_QUOTE_TURN_SCOPE is off, the previous body-first arXiv key is kept.
    """
    locator = _locator(receipt)
    loc_hit = _ARXIV.search(locator) if locator else None
    body_hit = _ARXIV.search(_flat(receipt)[:20000])
    stray = None
    if body_hit:
        bid = body_hit.group(0).lower()
        if bid not in locator.lower() and (not loc_hit or bid != loc_hit.group(0).lower()):
            stray = bid
    if _scope_on() and locator:
        if loc_hit:
            return loc_hit.group(0).lower(), stray
        return locator.lower(), stray
    if (not _scope_on()) and body_hit:
        return body_hit.group(0).lower(), stray
    if loc_hit:
        return loc_hit.group(0).lower(), stray
    if locator:
        return locator.lower(), stray
    if body_hit:
        return body_hit.group(0).lower(), stray
    return "read", stray


def _flat(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_flat(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_flat(item) for item in value)
    return ""
