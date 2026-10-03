"""
sanitizer.py — strip model-specific junk from Architect output before execution.

Live failure modes this neutralizes (run of 2026-06-10, gemma-4-e4b):
  * 20:31  `print("...")<unused56>` — a gemma special token leaked into the
           script body and became a SyntaxError on line 37.
  * 19:21  `import numpy as np\nimport matplotlib...` — the whole script was
           emitted with LITERAL backslash-n sequences instead of newlines, so
           Python saw "unexpected character after line continuation character".

Pure stdlib, no LLM. Conservative: each repair only fires on unambiguous
signatures, and clean text passes through byte-identical.
"""
from __future__ import annotations

import re

# Gemma / SentencePiece special-token leakage. Matched anywhere — these tokens
# are never legitimate content in a command or a script body.
_SPECIAL_TOKEN_RE = re.compile(
    r"<(?:unused\d+|pad|eos|bos|start_of_turn|end_of_turn|sep|cls|mask)>",
    re.IGNORECASE,
)

# A literal backslash-n (the two characters '\' 'n'), NOT a real newline, and
# not part of a longer escape like '\\n' inside a quoted string... we cannot
# fully parse intent, so the repair below only fires when the body has many
# literal \n and (almost) no real newlines — the unambiguous failure shape.
_LITERAL_NL = "\\n"


def strip_special_tokens(text: str) -> str:
    """Remove leaked special tokens. Safe on clean text."""
    if not text:
        return text or ""
    return _SPECIAL_TOKEN_RE.sub("", text)


def repair_literal_newlines(code: str) -> str:
    """If `code` was emitted as one physical line glued with literal \\n
    sequences (3+ of them, and at most 1 real newline), convert them to real
    newlines. Also converts literal \\t to 4 spaces and JSON-escaped quotes
    (\\" → ", \\' → ') in that same pass. Otherwise returns the input unchanged
    — a normal script that legitimately contains "\\n" inside string literals
    has many real newlines and never trips this.

    Live 2026-06-17: after \\n → newline conversion, f\\"R_comb...\\" remained
    as backslash-quote sequences. Python parses f\\ as name + line-continuation
    and errors "unexpected character after line continuation character". The
    model was JSON-escaping double quotes inside its EXPERIMENT body; de-escaping
    them here is safe (we're already in the "model emitted raw escape sequences"
    branch)."""
    if not code:
        return code or ""
    real_newlines = code.count("\n")
    literal_newlines = code.count(_LITERAL_NL)
    if literal_newlines >= 3 and real_newlines <= 1:
        repaired = (
            code
            .replace(_LITERAL_NL, "\n")
            .replace("\\t", "    ")
            .replace('\\"', '"')
            .replace("\\'", "'")
        )
        return repaired
    return code


# Headless-run blockers. Live 2026-06-11 13:47-13:51: a freshly written
# experiment ended in plt.show(), which blocks forever in a headless sandbox;
# the 60s kill fired twice (RUN, then DEBUG) and burned a failure strike on a
# script whose logic was fine.
_PLT_SHOW_RE = re.compile(r"\b(plt|pyplot)\s*\.\s*show\s*\(\s*\)")
_INPUT_LINE_RE = re.compile(r"(?m)^(\s*)input\s*\([^)\n]*\)\s*$")


def neutralize_blocking_calls(code: str) -> str:
    """Replace calls that block a headless run. plt.show() becomes
    plt.close('all') (figures are saved with savefig before show in every
    observed script); a bare top-level input(...) line becomes pass."""
    if not code:
        return code or ""
    out = _PLT_SHOW_RE.sub(lambda m: f"{m.group(1)}.close('all')", code)
    out = _INPUT_LINE_RE.sub(
        r"\1pass  # [V4] input() removed: headless run", out)
    return out


# LaTeX commands whose first letter is also a valid Python string escape:
# '\frac' in a NON-raw string becomes FORMFEED+'rac', '\tau' becomes TAB+'au'.
# Live 2026-06-12 02:39-03:06: matplotlib crashed on 'rac{d^2 S}' for 5+ cycles
# while she patched the wrong line (traceback points at savefig, where rendering
# happens, not at the corrupted label string). Doubling the backslash at write
# time makes the runtime string the intended LaTeX. Longer alternatives first.
_LATEX_COLLIDE_RE = re.compile(
    r"(?<!\\)\\(frac|text|times|tilde|theta|tau|to|nu|nabla|neq|ne|rho|right|"
    r"bar|beta|binom|big|alpha|approx|angle|vec|var[a-z]+)\b")


def escape_latex_in_strings(code: str) -> str:
    """Double lone backslashes before escape-colliding LaTeX commands.
    Bare '\n'/'\t' escapes are untouched (they never precede these words)."""
    return _LATEX_COLLIDE_RE.sub(lambda m: "\\\\" + m.group(1), code)


# Gemma emits 'RECORD: claim_C42 | ...' with a spurious 'claim_' prefix before
# the claim ID. The IDs are always 'C<n>' (e.g. 'C42'), never 'claim_C42'.
# Live 2026-06-16 16:00: every RECORD attempt used 'claim_C66', which the paper
# lookup refused; the deterministic fallback's required RECORD had the same prefix
# so it was also illegal, and the cycle burned on an enforcement block.
_CLAIM_PREFIX_RE = re.compile(r"(?i)^claim_")


def _strip_record_claim_prefix(command: str) -> str:
    """Strip spurious 'claim_' prefix from RECORD claim IDs."""
    # command starts with "RECORD:" (head already verified by caller)
    rest = command[len("RECORD:"):].lstrip(" ")
    if not _CLAIM_PREFIX_RE.match(rest):
        return command
    stripped = _CLAIM_PREFIX_RE.sub("", rest, count=1)
    return "RECORD: " + stripped


def clean_command(command: str) -> str:
    """Full pipeline for one Architect command (or chain segment)."""
    if not command:
        return command or ""
    out = strip_special_tokens(str(command))
    # Only attempt newline repair on verbs that carry a code body.
    head = out.split(":", 1)[0].strip().upper() if ":" in out else ""
    if head in {"EXPERIMENT", "WRITE", "FORGE", "PATCH", "PYTHON"}:
        out = repair_literal_newlines(out)
    if head in {"EXPERIMENT", "FORGE", "PYTHON", "WRITE"}:
        out = neutralize_blocking_calls(out)
    if head in {"EXPERIMENT", "FORGE", "PYTHON"}:
        # not WRITE: prose/markdown files legitimately contain single-\ LaTeX
        out = escape_latex_in_strings(out)
    if head == "RECORD":
        out = _strip_record_claim_prefix(out)
    return out
