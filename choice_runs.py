"""choice_runs -- her-choice-runs package (24 Oct 2026, at Jasper's decision 08:53 BST).

One switch per item; unset = on, "0" = the behaviour before this package.
rollback.ps1 -SwitchesOnly sets every switch below to 0.
"""
import os
import re

SWITCHES = {
    'ASTRA_FINAL_COMMAND_RUNS': '1 her stated FINAL COMMAND runs as written; the critic does not swap it',
    'ASTRA_FORGE_MODULE_RUNS': '2 FORGE into astra_tools: module redraft; the real selftest decides',
    'ASTRA_RUN_THEN_RECALL': '3 no hold before an EXPERIMENT; last-run recall is shown with the result',
    'ASTRA_NO_POST_FAIL_HEADINGS': '4 no refusal after a failure for missing OBSERVATION/BLOCKER',
    'ASTRA_NO_RETIREMENT': '5 no permanent retirement refusal; downgrade count shown as a fact',
    'ASTRA_TRUST_LINE_TRUE': '6 trust line says self-edits are open when ASTRA_SELF_EDIT_OPEN is on',
    'ASTRA_PLAIN_FACT_TEXT': '7 code-written first-person refusal/steering text as plain third-person fact',
    'ASTRA_GATES_LET_RUN': '8 identical-fail, novelty-claim, HYPOTHESIZE meta/family, SEARCH no-new-concepts, '
                           'value topic, research budget/rephrase and tether refusals removed',
    'ASTRA_SHE_TICKS_STEP': '9 a roadmap step she states done (or ticks [x] herself) counts as done',
}


def on(name: str) -> bool:
    return os.environ.get(name, '1').strip() != '0'


def say(new, old):
    """ASTRA_PLAIN_FACT_TEXT: the plain third-person text when on, the text before this package at 0."""
    return new if on('ASTRA_PLAIN_FACT_TEXT') else old


# ASTRA_PLAIN_FACT_TEXT (her-choice-runs item 7): the code-authored refusal/steering lines are written in her
# first-person voice (955e10484, "my whole mind reads in my own voice ... down to the comments"), so a refusal
# reads like her own conclusion. devoice() rewrites ONLY lines that begin with a code refusal/steering marker, and
# ONLY their pronouns, to plain third person. Her own words (experiment output, quoted diary/notes, research
# findings) do not start with these markers and are left exactly as hers.
_MARK = re.compile(r"^\s*(?:ERROR|BLOCKED|REFUSED|REFUSE|NOTE|NOT (?:RUN|WRITTEN)|Not written|CHECK BEFORE|"
                   r"ABORTED|HELD|STOP|WARNING|\[[A-Z_]{3,}\])")
_SUBS = [
    (r"\bI'm\b", "Astra is"), (r"\bI've\b", "Astra has"), (r"\bI'd\b", "Astra would"),
    (r"\bI'll\b", "Astra will"), (r"\bI am\b", "Astra is"), (r"\bI\b", "Astra"),
    (r"\bmyself\b", "herself"), (r"\bmine\b", "hers"),
    (r"\bmy\b", "her"), (r"\bMy\b", "Her"), (r"\bme\b", "her"),
]


def devoice(text):
    if not text or not on("ASTRA_PLAIN_FACT_TEXT"):
        return text
    out = []
    for ln in str(text).splitlines():
        if _MARK.match(ln):
            for pat, rep in _SUBS:
                ln = re.sub(pat, rep, ln)
        out.append(ln)
    return "\n".join(out)
