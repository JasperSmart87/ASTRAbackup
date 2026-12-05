"""
memory_bundle.py - Structured retrieval bundle for conscious reasoning.

Brain already retrieves short-term memory and verified truths. This module packages
those channels with project state and prior dialogue into labelled sections so the
synthesis prompt can distinguish "verified fact" from "record of something said".
"""

from __future__ import annotations

from typing import Any, Dict, List


def build_memory_bundle(vessel: Any, state: Any, query: str, *, limit: int = 3) -> str:
    try:   # fix177 ASTRA_RETRIEVAL_BUDGET: relevance + recency + importance on a per-turn cap; any error = old path
        import retrieval_budget as _rb  # noqa: PLC0415
        if _rb.on():
            return _rb.build_bundle(vessel, state, query, limit=limit)
    except Exception:  # noqa: BLE001
        pass
    project = _safe(lambda: state.load_project(), {})
    verified = _safe(lambda: vessel.get_context_box(query, status_filter="TRUE", limit=limit), "")
    recent = _safe(lambda: vessel.get_recent_buffer(limit=limit), "")
    dialogue = _dialogue_hits(vessel, query, limit=limit)

    sections = [
        "Verified facts:",
        _indent(verified or "No verified facts retrieved."),
        "",
        "Prior dialogue records:",
        _indent(dialogue or "No matching prior dialogue retrieved."),
        "",
        "Current project:",
        _indent(_format_project(project)),
        "",
        "Recent working memory:",
        _indent(recent or "No recent working memory."),
    ]
    return "\n".join(sections)


def _dialogue_hits(vessel: Any, query: str, *, limit: int) -> str:
    collection = getattr(vessel, "collection", None)
    if collection is None:
        return ""
    try:
        results = collection.query(
            query_texts=[query or ""],
            n_results=limit,
            where={"source": "Conversation"},
        )
        docs = results["documents"][0] if results and results.get("documents") else []
        return "\n".join(docs)
    except Exception:
        return ""


def _format_project(project: Dict[str, Any]) -> str:
    if not project:
        return "No project state available."
    title = project.get("title", "None")
    step = project.get("step", 0)
    active = project.get("active", False)
    history = project.get("history") or []
    last = str(history[-1])[:300] if history else "No project history yet."
    return f"title={title!r}, step={step}, active={active}\nlast={last}"


def _indent(text: str) -> str:
    return "\n".join("  " + line for line in str(text).splitlines())


def _safe(fn, default):
    try:
        return fn()
    except Exception:
        return default


__all__ = ["build_memory_bundle"]
