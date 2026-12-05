"""Shape of the live research_loop judge. Not the live file."""

from typing import Any, Dict, Optional


def judge(claim_text: str, measurements: Dict[str, Any], criterion: Optional[dict] = None) -> Optional[str]:
    """Compare a measurement with the criterion she already stated."""
    if __import__("os").environ.get("ASTRA_CLAIM_CRITERION", "0").strip() == "1":
        import learning_progress
        verdict = learning_progress.judge_criterion(claim_text, measurements, criterion)
        if verdict is not None:
            return verdict
    return None


def auto_cite(paper, result: str, query: str) -> list:
    """Record SEARCH hits that are already in the result."""
    return [query, result, paper]


def roadmap_grounding(tools_dir: str, claim: Optional[dict] = None) -> str:
    parts = ["MY REAL RESEARCH VERBS:"]
    if claim:
        parts.append(str(claim.get("id")))
    return "\n".join(parts)
