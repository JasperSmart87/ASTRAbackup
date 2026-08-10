"""
jurist.py — Adversarial fact adjudication: Prosecutor → Defense → Judge.

A claim flagged INCONCLUSIVE is put on trial against a pack of live web evidence. Three
near-deterministic LLM passes (temps 0.1 / 0.1 / 0.0) argue and rule. The verdict
(TRUE / FALSE / INCONCLUSIVE) plus a one-line rationale is written back to the Vessel.

Change from the original: the Jurist takes the shared LLMClient directly rather than a
fully-wired Brain. Its only dependency was query_lm anyway, so this removes a circular
edge from the object graph and lets the Jurist be built before Brain.
"""

from __future__ import annotations

import re
from typing import Tuple

from config import CONFIG
from log import get_logger

log = get_logger("JURIST")


class Jurist:
    def __init__(self, llm, cfg=CONFIG):
        self.llm = llm
        self.t = cfg.temp

    def adjudicate(self, existing_fact: str, raw_evidence_pack: str) -> Tuple[str, str]:
        log.info(f"Convening trial: '{existing_fact[:40]}…'")

        prosecutor_arg = self.llm.query(
            self._prosecution_prompt(existing_fact, raw_evidence_pack),
            system="You are an aggressive, purely logical prosecutor. You strictly obey instructions.",
            temp=self.t.prosecutor,
        )
        log.debug("Prosecution rests.")

        defense_arg = self.llm.query(
            self._defense_prompt(existing_fact, prosecutor_arg, raw_evidence_pack),
            system="You are a staunch, brilliant defense attorney. You strictly obey instructions.",
            temp=self.t.defense,
        )
        log.debug("Defense rests.")

        verdict_raw = self.llm.query(
            self._judge_prompt(existing_fact, prosecutor_arg, defense_arg, raw_evidence_pack),
            system="You are an impartial, perfectly logical judge. You do not use formatting.",
            temp=self.t.judge,
        )

        verdict, history = self._parse_ruling(verdict_raw)
        log.info(f"Trial concluded. Verdict: {verdict}")
        return verdict, history

    # ------------------------------------------------------------- prompts
    @staticmethod
    def _prosecution_prompt(fact: str, evidence: str) -> str:
        return f"""
        TARGET FACT: "{fact}"

        {evidence}

        ROLE: Ruthless Logical Prosecutor.
        TASK: Prove the TARGET FACT is FALSE or severely flawed using ONLY the EXHIBIT A evidence.

        RULES:
        1. You MUST cite specific phrases from the evidence.
        2. If the evidence is irrelevant or empty, state exactly: "No relevant evidence to prosecute."
        3. Keep your argument under 75 words.
        4. DO NOT use outside knowledge or hallucinate facts.
        """

    @staticmethod
    def _defense_prompt(fact: str, prosecution: str, evidence: str) -> str:
        return f"""
        TARGET FACT: "{fact}"
        PROSECUTOR'S ATTACK: "{prosecution}"

        {evidence}

        ROLE: Brilliant Defense Attorney.
        TASK: Find the logical flaws in the Prosecutor's attack. Argue why the TARGET FACT
        remains TRUE or plausible.

        RULES:
        1. Rely ONLY on EXHIBIT A.
        2. If the evidence is empty, argue the fact cannot be disproven and remains INCONCLUSIVE.
        3. Keep your argument under 75 words.
        4. DO NOT use outside knowledge.
        """

    @staticmethod
    def _judge_prompt(fact: str, prosecution: str, defense: str, evidence: str) -> str:
        return f"""
        FACT ON TRIAL: "{fact}"

        ARGUMENTS:
        Prosecution: {prosecution}
        Defense: {defense}

        {evidence}

        ROLE: Impartial Supreme Judge.
        TASK: Weigh the arguments against EXHIBIT A and output a final ruling.

        RULES OF JUDGMENT:
        - If EXHIBIT A is empty, irrelevant, or errored, you MUST rule INCONCLUSIVE.
        - Rule FALSE only on a direct, verified contradiction in EXHIBIT A.
        - Rule TRUE if the consensus of EXHIBIT A supports the fact.

        Format EXACTLY like this (no markdown asterisks):
        VERDICT: [TRUE, FALSE, or INCONCLUSIVE]
        HISTORY: [A single punchy sentence summarizing the deciding factor]
        """

    @staticmethod
    def _parse_ruling(verdict_raw: str) -> Tuple[str, str]:
        cleaned = verdict_raw.replace("*", "").replace("`", "").strip()
        v_match = re.search(r"VERDICT:\s*(TRUE|FALSE|INCONCLUSIVE)", cleaned, re.IGNORECASE)
        verdict = v_match.group(1).upper() if v_match else "INCONCLUSIVE"
        h_match = re.search(r"HISTORY:\s*(.*)", cleaned, re.IGNORECASE | re.DOTALL)
        history = (h_match.group(1).strip().split("\n")[0]
                   if h_match else "The court failed to log a cohesive history.")
        return verdict, history
