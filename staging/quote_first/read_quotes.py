"""Passages taken from this turn's read receipts.

The quotes are a view of those same receipt objects. Nothing is written to a
second file, and nothing spends another research step.
"""

from __future__ import annotations

import os
import re
from typing import Any

QUOTE_FIRST = "ASTRA_READ_QUOTE_FIRST"
NO_BLANK = "ASTRA_NO_BLANK_REPLY"

_READS = {"read_document", "read_url", "fetch_file"}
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
    """
    if os.environ.get(QUOTE_FIRST, "0").strip() != "1":
        return None
    question = str(question or "").strip()
    if not question:
        return None
    grouped: dict[str, list[dict[str, Any]]] = {}
    latest: dict[str, int] = {}
    for index, receipt in enumerate(receipts or []):
        if not _is_read(receipt):
            continue
        text = _text(receipt)
        if not text.strip():
            continue
        key = _document_key(receipt)
        grouped.setdefault(key, []).append({
            "page": _page(receipt),
            "text": text,
            "index": index,
        })
        latest[key] = index
    if not grouped:
        return None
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
        return None
    documents.sort(key=lambda item: item.pop("_order"), reverse=True)
    return {"documents": documents}


def _document_notes(key: str, question: str, full: str, spans: list[tuple[int, int, int | None]], pages: list[dict[str, Any]]) -> dict[str, Any]:
    words = _words(question)
    found = []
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


def _is_read(receipt: Any) -> bool:
    if not isinstance(receipt, dict) or receipt.get("success") is not True:
        return False
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    call = receipt.get("call") if isinstance(receipt.get("call"), dict) else {}
    return (args.get("action") or call.get("name")) in _READS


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


def _document_key(receipt: dict) -> str:
    found = _ARXIV.search(_flat(receipt)[:20000])
    if found:
        return found.group(0).lower()
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    for raw in (args.get("path"), args.get("url")):
        if isinstance(raw, str) and raw.strip():
            return raw.strip().lower()
    return "read"


def _flat(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_flat(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_flat(item) for item in value)
    return ""
