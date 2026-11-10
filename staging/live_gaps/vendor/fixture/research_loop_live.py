"""Shape of the live research_loop judge, for the anchor test. Not the live file."""


def judge(claim_text, measurements, criterion=None):
    if __import__("os").environ.get("ASTRA_CLAIM_CRITERION", "0").strip() == "1":
        import learning_progress
        verdict = learning_progress.judge_criterion(claim_text, measurements, criterion)
        if verdict is not None:
            return verdict
    return None


def auto_cite(paper, result: str, query: str):
    return [query, result, paper]


def roadmap_grounding(tools_dir, claim=None):
    parts = ["MY REAL RESEARCH VERBS:"]
    if claim:
        parts.append(claim.get("id"))
    return "\n".join(parts)
