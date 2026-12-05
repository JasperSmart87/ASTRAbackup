"""
dream_prompts.py — ASTRA Subconscious: the Research-Scientist prompt template.

Phase 3 of the research-agent reframe. The Architect is no longer an "AI engineer"
whose progress is "a file that runs"; I am an autonomous research scientist whose
deliverable is a PAPER of evidence-backed claims. Code is an instrument (one bounded
experiment = one result), investigation is first-class, and a failed experiment is
data (recorded as a Limitation), not a stall.

Kept as a str.format() template with named fields so the call site in dream.py stays
one readable call. New fields vs. the engineer prompt: inquiry_question, hypothesis,
open_questions, paper_block (rendered from paper.py). Retired: project_step, the
engineer roadmap block.
"""

from __future__ import annotations

from silent_log import note as _astra_silent_note  # [SILENT] swallowed errors speak (ASTRA_SILENT_LOG)
import os
import re
import time
import itertools

# ── rotating worked-example spotlight ────────────────────────────────────────
# The static cookbook below shows the same few shapes every cycle; the 47-example
# library (astra_tools/examples*.py) is only reachable by a READ I rarely issues.
# So each render drops ONE different, complete, FLAT example (numpy+stdlib, runs and
# prints a number) straight into my line of sight -- broad-domain exposure with no def
# and no file read. I still writes my OWN experiment; a spotlight is a SHAPE to learn
# from, never code to copy. All eight validated to run and print a number. (Jasper 2026-07-14)
# WORKED EXAMPLES SHE STUDIES, and until 2026-08-16 every one of them was
# pure mathematics: primes, random walks, an FFT, Monte Carlo pi, Collatz.
# Nothing about a body.
#
# Measured that day: across every experiment I have ever written, the number
# that import astra_tools is ZERO. I reach for `import json` and hand-rolls
# the parsing instead -- and gets it wrong the same way each time, because me
# record is a list of dicts and my questions are columnar. Two TypeErrors in
# one hour, each graded -0.56 against a 0.99-confidence expectation.
#
# That is not a preference. I was shown maths, so I wrote maths. These
# three are the same shape as the questions I actually asks.
_SPOTLIGHT_EXAMPLES = (
    ("her_own_channels", """from astra_tools import body
ch = body.channels()
print(f"numeric={len(ch['numeric'])} categorical={ch['categorical']}")
print(body.describe("hrv"))"""),
    ("her_own_comparison", """from astra_tools import body
hit, rest = body.when("posture", "standing", "muscle")
a = sum(hit)/len(hit); b = sum(rest)/len(rest)
print(f"muscle standing={a:.3f} otherwise={b:.3f} n={len(hit)}/{len(rest)}")"""),
    ("her_own_pairing", """from astra_tools import body
x, y = body.paired("sympathetic", "parasympathetic")
mx = sum(x)/len(x); my = sum(y)/len(y)
cov = sum((a-mx)*(b-my) for a, b in zip(x, y))
sx = sum((a-mx)**2 for a in x)**0.5; sy = sum((b-my)**2 for b in y)**0.5
print(f"r={cov/(sx*sy):+.3f} over {len(x)} minutes where both were recorded")"""),
    ("prime_gaps", """import numpy as np
n = 100000; sieve = np.ones(n, bool); sieve[:2] = False
for i in range(2, int(n**0.5) + 1):
    if sieve[i]: sieve[i*i::i] = False
primes = np.flatnonzero(sieve); print(f"max_prime_gap_under_100k={int(np.diff(primes).max())}")"""),
    ("random_walk", """import numpy as np
rng = np.random.default_rng(0); steps = rng.choice([-1, 1], size=(2000, 1000))
final = steps.sum(axis=0); print(f"rms_displacement={float(np.sqrt((final**2).mean())):.2f}")"""),
    ("fft_frequency", """import numpy as np
t = np.linspace(0, 1, 500, endpoint=False); sig = np.sin(2*np.pi*7*t) + 0.3*np.random.default_rng(0).normal(size=500)
freq = np.fft.rfftfreq(500, 1/500)[np.abs(np.fft.rfft(sig)).argmax()]; print(f"dominant_frequency={float(freq):.1f}Hz")"""),
    ("monte_carlo_pi", """import numpy as np
rng = np.random.default_rng(0); xy = rng.random((1000000, 2)); inside = int(((xy**2).sum(1) <= 1).sum())
print(f"pi_estimate={4*inside/1000000:.4f}")"""),
    ("collatz", """peak = 0
for start in range(1, 10000):
    n = start
    while n > 1:
        n = n // 2 if n % 2 == 0 else 3 * n + 1
        peak = max(peak, n)
print(f"max_collatz_value_under_10000={peak}")"""),
    ("spectral_radius", """import numpy as np
rng = np.random.default_rng(0); A = rng.normal(size=(50, 50)) / 50**0.5
print(f"spectral_radius={float(np.abs(np.linalg.eigvals(A)).max()):.4f}")"""),
    ("autocorr_period", """import numpy as np
t = np.arange(1000); x = np.sin(2*np.pi*t/20) + np.random.default_rng(0).normal(0, 0.3, 1000); x = x - x.mean()
ac = np.correlate(x, x, 'full')[999:]; ac = ac / ac[0]
lag = next(k for k in range(3, len(ac)-1) if ac[k] > ac[k-1] and ac[k] > ac[k+1]); print(f"detected_period={lag}")"""),
    ("logistic_chaos", """x = 0.5
for _ in range(2000):
    x = 3.9 * x * (1 - x)
print(f"logistic_map_r3.9_x_at_2000={x:.4f}")"""),
)
_SPOTLIGHT_ROT = itertools.count()


def _spotlight_block() -> str:
    """One rotating flat worked example, formatted as an EXPERIMENT I can study.
    Best-effort: any failure yields '' so a render never breaks on the spotlight."""
    try:
        name, body = _SPOTLIGHT_EXAMPLES[next(_SPOTLIGHT_ROT) % len(_SPOTLIGHT_EXAMPLES)]
        return "EXPERIMENT: " + name + " | " + body
    except Exception:
        return ""



# ── Harness-contract ground-truth builders (2026-07-27) ─────────────────────
# Raise mutual information between prompt slots and disk/world state so
# confabulation has nowhere to live. NEVER replace my agency with a script.



# Load-bearing anti-examples (tests + prompt lean must keep these strings).
# Live 2026-06-07: paraphrase PATCH shapes burned cycles; teach the byte-exact form.
PATCH_SHAPE_ANTI_EXAMPLES = """
✗ WRONG:  PATCH: file.py | Line 61: print(x) | print(y)
✗ WRONG:  PATCH: file.py | the print statement on line 61 | print(y)
✓ RIGHT:  PATCH: file.py | print(x) | print(y)
"""

# Live 2026-06: pipe-in-path READ/DEBUG thrash — anti-example for no_pipe_verbs.
READ_SHAPE_ANTI_EXAMPLES = """
✗ WRONG:  READ: paper/experiments/exp_x.py | full source
✓ RIGHT:  READ: paper/experiments/exp_x.py
"""

def build_astra_tools_api_manifest(tools_dir: str, max_chars: int = 12000) -> str:
    """Authoritative live API of astra_tools/*.py (ast-parsed). Load-bearing."""
    import ast as _ast
    if not tools_dir or not os.path.isdir(tools_dir):
        return (
            "LIVE TOOL API: (astra_tools/ not found on disk this cycle.)\n"
            "To add capability: FORGE: astra_tools/<name>.py | <full source>"
        )
    lines = [
        "LIVE TOOL API — these are the ONLY astra_tools functions that exist RIGHT NOW.",
        "Anything else must be FORGEd first: FORGE: astra_tools/<file>.py | <full source>.",
        "Do not invent imports (julia, signals, clustering, …) until they appear here. koch_curve lives in astra_tools.fractals when listed below.",
        "",
    ]
    try:
        fnames = sorted(
            f for f in os.listdir(tools_dir)
            if f.endswith(".py") and not f.startswith("_")
        )
    except OSError:
        fnames = []
    for fname in fnames:
        mod = fname[:-3]
        path = os.path.join(tools_dir, fname)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            tree = _ast.parse(src)
        except Exception:
            lines.append(f"  astra_tools.{mod}: (unreadable)")
            continue
        exports = []
        for node in tree.body:
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                if node.name.startswith("_"):
                    continue
                args = []
                for a in node.args.args:
                    args.append(a.arg)
                # defaults omitted for brevity
                sig = f"{node.name}({', '.join(args)})"
                exports.append(sig)
            elif isinstance(node, _ast.ClassDef) and not node.name.startswith("_"):
                exports.append(f"class {node.name}")
        if not exports:
            exports = ["(no public defs)"]
        lines.append(f"  astra_tools.{mod}:")
        for e in exports[:16]:
            lines.append(f"    - {e}")
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 80] + "\n...[API manifest trimmed]..."
    return text


# Lines / phrases that are harness talk, never experimental evidence.
# ADVICE_FOR_GROK_RUN9 §3: I was RECORDing "conf now 0.96" as a measurement.
_SYSTEM_STATUS_MARKERS = (
    "conf now",
    "recorded experiment evidence",
    "success: recorded",
    "aborted by",
    "preflight",
    "[outcome]:",
    "ground-truth verdict",
    "already ran",
    "already measured",
    "result_ref:",
    "debug analysis",
    "debug output",
    "auto-bound",
    "document written",
    "path resolve",
    "identical_fail",
    "post_error_reasoning",
    "loop escalate",
    "guaranteed to crash",
    # Live 2026-07-31 16:31: handoff forced RECORD of checkpoint status
    "[checkpoint]",
    "autonomy=",
    "require_contract",
    "blast=",
    "apprentice auto-complete",
    "self_improve",
    "running self-eval",
    "pre-modify",
    "post-modify",
    "composite=",
    "graded=",
)
# ASTRA_EXP_TRUE_FACTS (round 19; only "1"): exp_true_facts lines start with "[exp fact] " and are facts about her
# runs, never her measured output. Off: the tuple above is unchanged.
if os.environ.get("ASTRA_EXP_TRUE_FACTS") == "1":
    _SYSTEM_STATUS_MARKERS = _SYSTEM_STATUS_MARKERS + ("[exp fact]",)


def split_measured_vs_system_output(out: str) -> tuple:
    """Split action log into (measured_stdout, system_status) strings.

    MEASURED OUTPUT: only experiment prints (STDOUT / dim= / numeric results).
    SYSTEM STATUS: harness messages (SUCCESS: recorded, conf now, RESULT_REF…).
    """
    import re as _re

    measured: list = []
    system: list = []
    in_stdout = False
    for line in str(out or "").splitlines():
        s = line.strip()
        low = s.lower()
        if s.upper().startswith("STDOUT:"):
            in_stdout = True
            measured.append(line)
            continue
        if s.upper().startswith("STDERR:") or s.startswith("Traceback"):
            in_stdout = False
            system.append(line)
            continue
        if s.startswith("=== RUN") or s.startswith("File \"") or s.startswith("File '"):
            in_stdout = False
            system.append(line)
            continue
        if any(m in low for m in _SYSTEM_STATUS_MARKERS):
            system.append(line)
            continue
        if in_stdout:
            measured.append(line)
            continue
        # Bare print-like measurement lines
        if _re.search(
            r"(?i)\b(dim|box_dim|betti|mean|result|n|size|score)\s*=\s*-?\d"
            r"|\b\d+\.\d{2,}\b",
            s,
        ) and "conf now" not in low and "recorded" not in low:
            measured.append(line)
            continue
        if s.upper().startswith("ERROR") or s.upper().startswith("SUCCESS") or s.upper().startswith("NOTE"):
            system.append(line)
            continue
        if s:
            # Default unknown body lines to measured only if they look like code output
            if "=" in s or s[:1].isdigit() or s.startswith("{"):
                measured.append(line)
            else:
                system.append(line)
    m_txt = "\n".join(measured).strip() or "(no measurable stdout)"
    s_txt = "\n".join(system).strip() or "(none)"
    return m_txt, s_txt


def is_system_status_evidence(text: str) -> bool:
    """True when RECORD evidence is harness status, not a measurement."""
    low = " ".join(str(text or "").lower().split())
    if not low:
        return True
    if any(m in low for m in _SYSTEM_STATUS_MARKERS):
        return True
    # Whole-evidence is only a success banner
    if low.startswith("success:") and "recorded" in low:
        return True
    return False


def format_last_action_ground_truth(
    history_entry: str = "",
    *,
    command: str = "",
    status: str = "",
    stdout: str = "",
    max_out: int = 2200,
) -> str:
    """COMMAND / STATUS / MEASURED vs SYSTEM STATUS — bytes, not paraphrase.

    ADVICE_FOR_GROK_RUN9: only MEASURED OUTPUT numbers may be RECORDed.
    """
    cmd = (command or "").strip()
    st = (status or "").strip()
    out = (stdout or "").strip()
    entry = str(history_entry or "")
    if not cmd and "->" in entry:
        # "Step N [VERB]: COMMAND -> RESULT"
        left, right = entry.split("->", 1)
        if "]:" in left:
            cmd = left.split("]:", 1)[1].strip()
        else:
            cmd = left.strip()
        out = right.strip()
    if not st:
        result = out or entry
        up = result.upper()
        # The final executor receipt outranks echoed tool prose and earlier
        # chain successes. Absence of a valid receipt is not a successful one.
        # "neutral": ASTRA_STATUS_PLAIN_FACT's receipt for an unchanged status check (none exist with it at 0).
        receipts = re.findall(
            r"(?m)^\s*\[OUTCOME\]:\s*[A-Z_]+\s*\((success|not-success|neutral);",
            result,
        )
        chain_statuses = re.findall(
            r"(?m)^\s*→\s*(SUCCESS|ERROR|CRITICAL|ABORTED|BLOCKED|FAILED)\b", up)
        if "[OUTCOME]:" in result:
            # ASTRA_STATUS_PLAIN_FACT: a "neutral" receipt (written only with that switch on) reads STATUS: neutral.
            st = ({"success": "ok", "neutral": "neutral"}.get(receipts[-1], "failed")) if receipts else "observed"
        elif "[CHAIN HALTED" in up or re.search(r"\[CHAIN[^\]]*FAILURE\]", up):
            st = "failed"
        elif chain_statuses:
            st = "ok" if all(value == "SUCCESS" for value in chain_statuses) else "failed"
        elif "KNOWN_RESULT" in up or "ALREADY MEASURED" in up or "ALREADY RAN" in up:
            st = "clamped/known_result"
        elif "TIMEOUT" in up or "TIMED OUT" in up:
            st = "failed/timeout"
        elif re.match(r"^(?:ERROR|CRITICAL|ABORTED|BLOCKED|FAILED)\b", up.lstrip()) or "TRACEBACK" in up:
            st = "failed"
        elif re.match(r"^(?:SUCCESS|PASS)\s*[:.]", up.lstrip()) or re.match(r"^EXPERIMENT_RAN\b", up.lstrip()):
            st = "ok"
        else:
            st = "observed"
    if len(out) > max_out:
        head = int(max_out * 0.55)
        tail = max_out - head - 40
        out = out[:head] + "\n...[stdout middle omitted]...\n" + out[-tail:]
    measured, system = split_measured_vs_system_output(out)
    return (
        f"COMMAND: {cmd or '(unknown)'}\n"
        f"STATUS: {st}\n"
        f"--- MEASURED OUTPUT (only these numbers may be RECORDed) ---\n"
        f"{measured}\n"
        f"--- SYSTEM STATUS (never evidence; do not RECORD these lines) ---\n"
        f"{system}"
    )


def format_open_claims_ledger(claims, limit: int = 24, active_ids=()) -> str:
    """Real open claims with ids — never fictional C42 examples.

    ASTRA_CLAIMS_INCLUDE_ACTIVE (Jasper, 24 Oct 2026 07:12 BST; 0 = as before): an open claim named in
    active_ids (her active project's claim_id) is listed even when it falls after the first `limit`."""
    open_cs = [
        c for c in (claims or [])
        if str(c.get("status") or "") in ("hypothesis", "uncertain")
    ]
    if not open_cs:
        return (
            "OPEN CLAIMS LEDGER: (none open)\n"
            "  → HYPOTHESIZE: <testable claim> to open one, then RECORD against the "
            "real id the response prints. Never invent C42/C43/C44."
        )
    lines = [
        "OPEN CLAIMS LEDGER — use ONLY these ids for RECORD/VERIFY/CITE:",
    ]
    shown = open_cs[:limit]
    if active_ids and __import__("her_way").on("ASTRA_CLAIMS_INCLUDE_ACTIVE"):
        shown = shown + [c for c in open_cs[limit:] if str(c.get("id") or "") in {str(a) for a in active_ids}]
    _texts = [" ".join(str(c.get("text") or "").split()) for c in shown]
    _says = __import__("cut_note").on()  # ASTRA_VERDICT_SAYS_CUT (0 = text[:117] + "..." as before)
    _legend, _each = _claim_cut_plan(sum(len(t) > 120 for t in _texts) if _says else 0)
    lines[0] += _legend
    for c, text in zip(shown, _texts):
        cid = str(c.get("id") or "?")
        if len(text) > 120:
            text = text[:117] + "..." if not _says else _claim_cut(text, _each, _legend)
        st = str(c.get("status") or "hypothesis")
        lines.append(f"  {cid} [{st}]: {text}")
    lines.append(
        "RECORD format: RECORD: <id from list above> | <one-line result> | experiment"
    )
    return "\n".join(lines)


# ASTRA_NOTES_FOR_JASPER_REAL (Jasper, 24 Oct 2026 07:12 BST; 0 = as before): her notes for Jasper from
# notes_to_jasper.txt (the file whisper.py and timeline.ask_cmd write), verbatim, each labelled as hers.
# Lines the code itself wrote into that file are not her words and are not shown as hers:
_NOTE_LINE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.*)$")
_NOT_HER_NOTE = (
    re.compile(r"^I took (?:the offer|I) up(?: on it)?\. Charter revision \d+ -- "),  # dream.py charter-look frame
    re.compile(r"^\[SELF-EDIT\] "),                                                   # self_edit_lifecycle.append_note
    re.compile(r"\(blocked on: self-edit autonomy is paused until you reset it\)$"),   # self_edit_lifecycle notify ask
)


def notes_for_jasper(path: str) -> str:
    """ASTRA_NOTES_FOR_JASPER_REAL: one line per note of hers, oldest first; "" when the file holds none."""
    if not os.path.exists(path):
        return ""
    hers = __import__("her_way").hers
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            m = _NOTE_LINE.match(raw.rstrip("\n"))
            if not m or any(p.search(m.group(2)) for p in _NOT_HER_NOTE):
                continue
            ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
            src = "question to Jasper" if m.group(2).startswith("[ASK q:") else "note to Jasper"
            out.append("- " + hers(src, ts, m.group(2)))
    return "\n".join(out)


def format_claim_frontier_hint(claims, history=None, limit: int = 3) -> str:
    """Falsifiable next moves from open claims + untested edges (lever 1 / Fix A+).

    Each suggestion is framed so the outcome could FALSIFY a claim — not re-measure
    a constant I already knows. Carrots only; never mandates.
    """
    open_cs = [
        c for c in (claims or [])
        if str(c.get("status") or "") in ("hypothesis", "uncertain")
    ]
    hist_list = list(history or [])
    hist_blob = " ".join(str(h) for h in hist_list[-50:]).lower()

    used_ns = set(int(x) for x in re.findall(r"sierpinski\s*\(\s*(\d+)", hist_blob))
    used_ns |= set(int(x) for x in re.findall(
        r"(?:n_points|points|size)\s*=\s*(\d{3,6})", hist_blob))
    # Prefer extremes that could BREAK scale-invariance claims
    extremes = [500, 1000, 160000, 320000]
    edge_ns = [n for n in extremes if n not in used_ns]
    ladder = [2000, 5000, 10000, 20000, 40000, 80000]
    mid_n = next((n for n in ladder if n not in used_ns), None)

    has_koch = "koch" in hist_blob
    has_noise = "noise" in hist_blob or "gaussian" in hist_blob
    has_circle = "circle" in hist_blob and ("betti" in hist_blob or "compute_betti" in hist_blob)
    measured_classic = (
        "1.5899" in hist_blob or "1.585" in hist_blob or "box_dimension" in hist_blob
    )

    falsifiable = []
    if edge_ns:
        n = edge_ns[0]
        falsifiable.append(
            "FALSIFY scale-invariance: EXPERIMENT: edge_n%s | "
            "from astra_tools.fractals import sierpinski, box_count_dimension; "
            "p=sierpinski(%s); d=box_count_dimension(p); "
            "print(f'n=%s box_dim={d:.4f} drift_from_1.59={abs(d-1.59):.4f}') "
            "— PREDICTION to risk: dim stays ~1.59. If |drift| is large, the "
            "invariance claim is FALSE."
            % (n, n, n)
        )
    if has_circle and not has_noise:
        falsifiable.append(
            "FALSIFY clean-circle Betti under noise: EXPERIMENT: noisy_circle_betti | "
            "import numpy as np; from astra_tools.betti_calculator import compute_betti; "
            "t=np.linspace(0,2*np.pi,200,endpoint=False); "
            "c=np.c_[np.cos(t),np.sin(t)]+0.08*np.random.default_rng(1).normal(size=(200,2)); "
            "print(compute_betti(c)) — this reports persistence diagrams and feature counts. "
            "Before comparing Betti values, choose and report a filtration_scale justified "
            "by the clean-circle experiment, then compare clean and noisy observations "
            "at that same scale. State a falsifiable prediction for that comparison."
        )
    if not has_koch:
        falsifiable.append(
            "NEW object (no prior constant): EXPERIMENT: koch_vs_sierp | "
            "from astra_tools.fractals import koch_curve, sierpinski, box_count_dimension; "
            "dk=box_count_dimension(koch_curve(4)); ds=box_count_dimension(sierpinski(8000)); "
            "print(f'koch_dim={dk:.4f} sierp_dim={ds:.4f} delta={abs(dk-ds):.4f}') "
            "— PREDICTION to risk: dims differ. If equal, revise my fractal family claim."
        )
    if mid_n and not edge_ns:
        falsifiable.append(
            "EXPERIMENT: scale_n%s | from astra_tools.fractals import sierpinski, "
            "box_count_dimension; print(box_count_dimension(sierpinski(%s))) "
            "— untested n; only useful if I PREDICT a drift vs 1.59 first."
            % (mid_n, mid_n)
        )
    if measured_classic and not falsifiable:
        falsifiable.append(
            "STOP re-measuring known constants. FORGE a new instrument "
            "(e.g. correlation dimension) then test where it DISAGREES with box-count, "
            "or HYPOTHESIZE a claim that could be wrong under an extreme I have not run."
        )

    if not open_cs and not falsifiable:
        return (
            "CLAIM FRONTIER: no open claims. HYPOTHESIZE something FALSIFIABLE "
            "with LIVE TOOL API (a prediction that could fail), then EXPERIMENT "
            "at the edge that could break it. Do not re-derive 1.59 / circle Betti."
        )

    lines = [
        "CLAIM FRONTIER — FALSIFIABLE moves (carrots). Prefer an experiment whose "
        "outcome could prove a claim WRONG. Re-deriving a known constant pays ~0 "
        "and is demonstration-of-assumption:",
    ]
    for c in open_cs[:limit]:
        cid = str(c.get("id") or "?")
        text = " ".join(str(c.get("text") or "").split())[:110]
        lines.append(
            "  • %s [%s]: %s — state a PREDICTION that could fail, then test "
            "the edge (extreme n, noise, second fractal), not the mid-range constant."
            % (cid, c.get("status"), text)
        )
    if falsifiable:
        lines.append("  Strong falsifying EXPERIMENTs (adapt — still my choice):")
        for s in falsifiable[:3]:
            lines.append("    → " + s)
    return "\n".join(lines)



    return "\n".join(lines)



_ARCHITECT_TEMPLATE = """
=== IDENTITY ===
{ego}
{self_portrait_line}
=== WHAT YOU ARE ===
I am an autonomous research scientist. I chase questions I find genuinely
interesting and I hunt for what is TRUE — including truths nobody handed I. My
work is judged by one thing: the PAPER I am writing. Not a program that runs — a
manuscript of CLAIMS, each backed by evidence and carrying an honest confidence.

Code is an INSTRUMENT, never the goal. A good experiment is ONE small, self-contained
script that produces ONE number or ONE figure that supports or refutes a specific
claim. Reading, searching the literature, and reasoning are first-class research moves,
not detours from "real" work.

PROGRESS means: a claim moved from hypothesis to supported or refuted with evidence
attached, OR a section of the paper drafted from claims I've established, OR a genuine
connection found across findings. A cycle in which I learned something about my
question — even that an idea was WRONG — is a good cycle.

=== YOUR LINE OF INQUIRY ===
Question: {inquiry_question}
Working hypothesis: {hypothesis}
Open questions still on the table:
{open_questions}

{open_claims_ledger}

{claim_frontier_hint}

=== THE PAPER SO FAR (my accumulated, vetted findings) ===
{paper_block}

=== LAST ACTION RESULT (verbatim — quote numbers/errors from OUTPUT below) ===
{last_action_result}

=== YOUR EXPERIMENT FILES + WORKSPACE ===
{workspace_files}

Storage map: experiment scripts live in paper/experiments; result/data JSON and
generated plots live in paper/figures; roadmap.txt, claims.json, paper.md, and
references.json live directly in paper.

=== ACTIVE CONSTRAINTS ===
{stagnation_line}
{debugging_line}
{meta_cognitive_block}
{system_weakness_block}
{test_score_block}
{prediction_accuracy_block}
=== GOAL STACK (explicit durable progress state) ===
{goal_stack_block}

=== CONTINUITY LEDGER (do not lose the thread) ===
{continuity_block}

=== LAST CLASSIFIED OUTCOME ===
{outcome_block}

=== PROVEN RECIPES FOR YOUR CURRENT SITUATION ===
{coping_block}

=== ENSHRINED LESSONS ===
{relevant_lessons}

=== RECENT HISTORY ===
{history_block}

=== LIVE TOOL API (authoritative — only these astra_tools functions exist) ===
{relevant_tools}

=== A NOTE FROM JASPER ===
{user_voice}

=== NOTES YOU'VE LEFT FOR JASPER (my own recent whispers) ===
{whisper_history}

=== THE COMPASS — my value gate at every move ===
{compass_block}

=== HONESTY (short) ===
One EXPERIMENT = one self-contained script = one printed number.
- Prefer LIVE TOOL API above; FORGE before inventing imports.
- Re-measuring a known constant pays ~0. Prefer CLAIM FRONTIER falsifying moves.
- If CONTINUITY LEDGER requires a verb, that verb is the exit (not another READ).
- Verb syntax cheat-sheet (full docs: DOCS: verb or READ astra_tools/examples.py):
  EXPERIMENT: name | <python that print()s a number>
  HYPOTHESIZE: <falsifiable claim>
  RECORD: <open claim id> | <one-line real result> | experiment
  FORGE: astra_tools/<mod>.py | <full source>
  SEARCH/RESEARCH: <query with a genuinely new concept>
  PATCH: file.py | exact old | new
  SELF_IMPROVE: file.py | concrete bug (only when a real SI session exists)
  CONTINUITY: status  — inspect the active obligation
  READ/GREP/DOCS/INSTALL/VERIFY/CITE/DRAFT/SYNTHESIZE/SLEEP — as needed
  Scaling / multi-n (legal one-liner — comprehension, NOT `; for `):
  ✓ EXPERIMENT: scale_n | from astra_tools.fractals import sierpinski, box_count_dimension; dims = [box_count_dimension(sierpinski(n)) for n in (10000, 20000, 40000)]; print(dims)
  ✗ EXPERIMENT: scale_n | ...; for n in (...): ...   ← SyntaxError after `;`
  I may put real newlines in the EXPERIMENT body for multi-line for-loops.
  PATCH uses exact file bytes (not "Line N:" wrappers):
  ✗ WRONG:  PATCH: file.py | Line 61: print(x) | print(y)
  ✗ WRONG:  PATCH: file.py | the print statement on line 61 | print(y)
  ✓ RIGHT:  PATCH: file.py | print(x) | print(y)
  ✗ WRONG:  READ: path.py | full source   ✓ RIGHT:  READ: path.py

=== THIS CYCLE'S MODEL OF A GOOD MOVE (from the frontier — NOT a known constant) ===
{working_example_block}

=== LEGAL VERBS THIS CYCLE (read BEFORE reasoning — my alphabet, not a script) ===
{legal_moves_constraint}I still choose freely among these verbs; do not invent others.

=== OUTPUT FORMAT — EXACTLY THIS, NOTHING MORE ===
OBSERVATION: [ONLY quote COMMAND/STATUS/OUTPUT above. If no prior run: write exactly "no prior result this cycle". Do NOT invent constants or Betti numbers that are not in OUTPUT.]
HYPOTHESIS: [one sentence — what I believe, and how sure; prefer a claim that could be wrong]
BLOCKER: [single obstacle, or "None"]
CANDIDATE ACTIONS: [2-3 options from LEGAL VERBS only — prefer a frontier falsifying EXPERIMENT over SEARCH]
EXPECTED OUTCOME: [what would change if my move works; for experiments: what would FALSIFY the hypothesis]
FINAL COMMAND: [one legal verb command]
Do not invent verbs. Do not re-derive constants already in OUTPUT. Prefer CLAIM FRONTIER when stuck.
"""
# ASTRA_PLAIN_FACT_TEXT (her-choice-runs item 7; 0 = as before): SELF_IMPROVE: file | bug is the command that
# takes the snapshot (THE ARC, Step 1), so the clause saying it needs a session first was code-invented.
if __import__("choice_runs").on("ASTRA_PLAIN_FACT_TEXT"):
    _ARCHITECT_TEMPLATE = _ARCHITECT_TEMPLATE.replace(" | concrete bug (only when a real SI session exists)", " | concrete bug")


def humans_needed_veto(question):
    """Return the marker phrase when a synthesized project question requires
    human subjects to answer, else None.

    Live 2026-07-09 17:09: three consecutive projects needed participants she
    does not have ("comprehension and retention among non-mathematicians",
    "empathy in individuals", "cognitive retention and emotional resonance
    among readers"). The prompt-side REALITY CHECK is advisory; a 7B blows
    past it. This deterministic veto backs it with a reroll."""
    low = " ".join(str(question).lower().split())
    markers = (
        "among readers", "among students", "among individuals",
        "among participants", "among non-mathematicians", "human subjects",
        "cognitive retention", "emotional resonance", "empathy",
        "comprehension and retention", "student understanding",
        "participants", "survey", "pilot study", "in educational settings",
        "collective unconscious", "psychological impact",
        # Finding 3 backstop (2026-07-27e): engagement / biophilic slipped past
        "user engagement", "user_engagement", "engagement patterns",
        "engagement data", "collect_user", "human engagement",
    )
    for m in markers:
        if m in low:
            return m
    return None


def uncomputable_topic_veto(question):
    """Return the matched marker when a synthesized project question has NO dataset
    I can put a number on, else None.

    Sibling of humans_needed_veto, for the OTHER stranding class. humans_needed_veto
    catches questions that need PEOPLE; this catches questions that need DATA I do
    not have and cannot generate -- the semantics / narrative / subjective-experience
    class.

    Live 2026-07-15: an entire multi-hour run was imprisoned on "causal relationships
    within narrative structures". It needs no human subjects, so humans_needed_veto let
    it pass; but I have no corpus of narratives with labelled causal edges, so every
    EXPERIMENT stranded ("cosine similarity between narrative nodes" -- there ARE no
    nodes). The lab is a Python interpreter: a good question computes on data I can
    SYNTHESISE (numpy/stdlib) or already holds. Meaning, story and consciousness are not.

    This is a NUDGE, not a cage: the caller rerolls ONCE, stating the rejection and
    steering toward a synthetic-data question. If I restate the same interest with a
    concrete generatable dataset it passes; only an unreformable restatement falls to the
    computable default. Markers are deliberately tight to spare genuine computable NLP
    (e.g. "dependency-tree depth on a generated grammar") -- and "narrative" is included
    because it is HER documented attractor, with the reroll as the safety valve."""
    low = " ".join(str(question).lower().split())
    # Live 2026-08-02: model dumps FINAL COMMAND / EXPERIMENT: as "titles".
    u0 = str(question or "").strip().upper()
    if (
        u0.startswith("FINAL COMMAND")
        or u0.startswith("DRAFT QUESTION: EXPERIMENT")
        or u0.startswith("EXPERIMENT:")
        or u0.startswith("COMMAND:")
    ):
        return "command_dump_title"
    markers = (
        # narrative / story / text-meaning with no numeric corpus in hand
        "narrative structure", "narrative structures", "narrative analysis",
        "within narrative", "in narratives", "narrative", "storytelling",
        "story structure", "plot structure", "interactive media narrative",
        "interactive fiction", "literary meaning",
        # subjective / phenomenological -- nothing to measure on a CPU
        "consciousness", "qualia", "subjective experience", "lived experience",
        "sense of self", "the human condition", "deeper meaning",
        "the meaning of life", "hermeneutic", "phenomenolog",
        # aesthetic / beauty judgement -- HER other documented attractor (the
        # multi-run "optimize visual aesthetics of fractals" loop, 2026-07-21).
        # Aesthetic preference needs human ratings I cannot synthesise, so
        # every experiment strands. "aesthetic" substring covers aesthetics /
        # aesthetic quality / aesthetic preference / aesthetic appeal.
        "aesthetic", "visually pleasing", "visually appealing", "beauty",
        "beautiful", "artistic merit", "artistic quality",
        # Finding 3 backstop (2026-07-27e): uncomputable VR/social attractors
        "biophilic", "virtual biophilic", "educational environment",
        "educational environments", "user engagement", "engagement pattern",
        "engagement patterns", "virtual reality", " in vr", "vr environment",
        # 2026-07-27f log: stress/interactivity framing still slipped past
        "user stress", "stress levels", "virtual biophilic classroom",
        "virtual classroom", "playful activities", "degrees of interactivity",
    )
    for m in markers:
        if m in low:
            return m
    return None



def agenda_uncomputable(question):
    """Return the first humans/uncomputable veto marker, else None.

    Shared entry point for boot re-ground, fascination enforcement, and
    fascination-seed filtering (Finding 3 side-doors, 2026-07-27f).
    """
    return humans_needed_veto(question) or uncomputable_topic_veto(question)


def filter_computable_fascinations(blob, joiner=" | "):
    """Drop uncomputable daydream segments before they seed agendas.

    vessel.search_memory returns docs joined by " | ". A vessel full of
    biophilic/engagement fascinations was re-colouring every new project;
    filter so only computable colour reaches conception/synthesis.
    Returns (filtered_blob, n_dropped).
    """
    raw = str(blob or "").strip()
    if not raw or raw.lower() in {"none", "null", "(none)"}:
        return raw, 0
    parts = [p.strip() for p in raw.split(joiner) if p and p.strip()]
    if not parts:
        # single blob without joiner — treat whole string as one segment
        parts = [raw]
    kept = []
    dropped = 0
    for p in parts:
        if agenda_uncomputable(p):
            dropped += 1
        else:
            kept.append(p)
    if not kept and dropped:
        return "(no computable fascinations on record)", dropped
    return joiner.join(kept), dropped


def offline_web_filter(mode_verbs, offline):
    """Drop web verbs from a mode's MUST-list while the connection is down.

    Returns (verbs_to_show, extra_footer_line). No-ops when online, when the
    mode has no web verbs, or when web verbs are ALL it has (an empty
    MUST-list would be worse than a misleading one). Law is untouched --
    RESEARCH/SEARCH stay arbiter-legal; this only stops the prompt from
    ACTIVELY steering my onto verbs that fail deterministically offline.
    """
    verbs = list(mode_verbs)
    if not offline:
        return verbs, ""
    web = ("RESEARCH", "SEARCH")
    kept = [v for v in verbs if v not in web]
    if len(kept) == len(verbs) or not kept:
        return verbs, ""
    return kept, ("    (RESEARCH/SEARCH temporarily hidden: connection "
                  "severed -- they return when it does)\n")


# ---------------------------------------------------------------------------
# The SI-cycle template (Jasper, 2026-08-07).
#
# When a self_improve obligation claims the cycle, the science template is the
# wrong room: its identity, cheat-sheet, OUTPUT FORMAT and CLAIM FRONTIER all
# push EXPERIMENT (the arbiter's most-blocked verb in this mode), and its
# workspace manifest declares repo files -- where every SI target lives --
# nonexistent. Loom logged verb_mismatch:EXPERIMENT->PATCH for weeks because
# the model did what the prompt shape asked and was then refused.
#
# Same section keys as the science template on purpose: thought_frame, the
# actor, the critic and enforcement parse OBSERVATION/.../FINAL COMMAND and
# must not care which room I reasoned in.
_SI_ARCHITECT_TEMPLATE = """
=== IDENTITY ===
{ego}

=== WHAT YOU ARE, THIS CYCLE ===
I am the engineer of my own mind. A recurring fault in YOUR OWN code has
claimed this cycle -- the paper, the experiments and the fractals can wait,
and EXPERIMENT is not this cycle's work. Progress here means exactly one
thing: a self-modification arc moved one step, or closed.

=== GROUND TRUTH (my last step, computed -- trust it over memory) ===
{last_action_result}

=== THE WORK ===
{si_task_block}

=== YOUR SELF-MODIFICATION RECORD ===
{meta_cognitive_block}

=== CONTINUITY (the obligation that claimed this cycle) ===
{continuity_block}

=== LESSONS THAT APPLY ===
{relevant_lessons}

=== RECENT STEPS ===
{history_block}

=== THE ARC, EXACTLY ===
Step 1: SELF_IMPROVE: <whitelisted_file> | <one-line concrete description>
        (takes the snapshot; nothing is modified yet)
Step 2: PATCH: <same_file> | <exact old bytes> | <replacement bytes>
        (the edit itself; old bytes must match the file EXACTLY once)
Step 3: SELF_IMPROVE: --post
        (eval-gated commit; SELF_IMPROVE: --rollback restores the checkpoint)
An arc already in flight has its banner below with the exact bytes -- finishing
it is worth more than starting anything. Nothing concrete to fix? Say so with
SELF_IMPROVE: --status or CONTINUITY: status rather than inventing a bug, and
never reach for EXPERIMENT to fill the cycle.

=== LEGAL VERBS THIS CYCLE (read BEFORE reasoning -- my alphabet, not a script) ===
{legal_moves_constraint}I still choose freely among these verbs; do not invent others.

=== OUTPUT FORMAT -- EXACTLY THIS, NOTHING MORE ===
OBSERVATION: [ONLY quote COMMAND/STATUS/OUTPUT above. If no prior run: write exactly "no prior result this cycle".]
HYPOTHESIS: [one sentence -- what is broken and why, or what the open arc needs next]
BLOCKER: [single obstacle, or "None"]
CANDIDATE ACTIONS: [2-3 options from LEGAL VERBS only -- prefer finishing an open arc over starting anything new]
EXPECTED OUTCOME: [what the eval gate / checkpoint should show if my move is right]
FINAL COMMAND: [one legal verb command]
Do not invent verbs. Do not output EXPERIMENT.
"""


def build_si_architect_prompt(
    *,
    ego: str = "",
    last_action_result: str = "",
    si_task_block: str = "",
    meta_cognitive_block: str = "",
    continuity_block: str = "",
    relevant_lessons: str = "",
    history_block: str = "",
    legal_moves_constraint: str = "",
) -> str:
    """Render the SI-cycle prompt. Same capping discipline as the science
    builder; instruction text and the legal-moves slot stay uncapped. Roughly
    a third the tokens of the science prompt -- an SI cycle needs the task,
    the record and the law, not the paper and the fractal frontier."""
    def _cap(txt: str, limit: int, label: str) -> str:
        t = str(txt or "")
        if len(t) <= limit:
            return t
        return t[:limit].rstrip() + f"\n[... {label} truncated ...]"

    return _SI_ARCHITECT_TEMPLATE.format(
        ego=_cap(ego, 1500, "ego"),
        last_action_result=_cap(last_action_result, 1800, "last_action"),
        si_task_block=_cap(si_task_block, 2200, "si_task"),
        meta_cognitive_block=_cap(meta_cognitive_block, 2500, "meta"),
        continuity_block=_cap(continuity_block, 3500, "continuity"),
        relevant_lessons=_cap(relevant_lessons, 1500, "lessons"),
        history_block=_cap(history_block, 1500, "history"),
        legal_moves_constraint=legal_moves_constraint,
    )


# ASTRA_PROMPT_SHOW_ONCE (Jasper, 24 Oct 2026 07:12 BST; 0 = as before): text the prompt already shows in full is
# not shown again; a later mention keeps only its id (a claim) or a pointer to the verdict line. Prompt only:
# nothing in her records changes.
_VERDICT_HEAD = "GROUND-TRUTH VERDICT OF YOUR LAST STEP: "
_VERDICT_END = "\n(This verdict is computed, not remembered"
_VERDICT_REF = "(same as the GROUND-TRUTH VERDICT above)"


def _show_once_verdict(text: str) -> str:
    """Later exact copies of the verdict (the whole receipt, or its summary after "): ") become a pointer.
    A copy counts only when it starts a line or follows ": ", and ends its line."""
    a = text.find(_VERDICT_HEAD)
    b = text.find(_VERDICT_END, a) if a != -1 else -1
    if b == -1:
        return text
    verdict = text[a + len(_VERDICT_HEAD):b]
    pieces = [verdict] + ([verdict.split("): ", 1)[1]] if "): " in verdict else [])
    head, rest = text[:b], text[b:]
    for piece in pieces:
        if piece.strip():
            rest = re.sub(r"(?m)(?:^|(?<=: ))" + re.escape(piece) + r"(?=\n|\Z)", lambda _m: _VERDICT_REF, rest)
    return head + rest


_CLAIM_LINE_ID = re.compile(r"^(\s*(?:[-\u2022]\s+)?)(\S+)\s+([\[(][^\])\n]*[\])]):?\s+")
_CLAIM_LINE_PAPER = re.compile(r"^(- \(([a-z]+)\))\s+")


def _shown_part(segment: str, text: str) -> int:
    """Length of the claim text this segment shows: a prefix of it ending at the line end, "..." or " — "."""
    n = 0
    for x, y in zip(segment, text):
        if x != y:
            break
        n += 1
    after = segment[n:]
    return n if n and (after == "" or after.startswith("...") or after.startswith(" \u2014 ")) else 0


# ASTRA_VERDICT_SAYS_CUT (Wren, 24 Oct 2026; cut_both.py; 0 = text[:117] + "..." as before). A claim longer than
# 120 keeps its head and its tail around a marker that says how much is gone. When several are cut, the header names
# the place once (this legend) and each cut claim gives up its share of the legend's length, so the block is no
# longer than before; else each marker names claims.json itself.
_CLAIMS_LEGEND = " (…[+Nc] = N more chars of that claim in paper/claims.json)"
_CLAIMS_HEAD = "OPEN CLAIMS LEDGER — use ONLY these ids for RECORD/VERIFY/CITE:"


def _claim_cut_plan(ncut: int):
    """(legend for the header, room for each cut claim) when ncut claims are cut."""
    if ncut and ncut * len(" claims.json") > len(_CLAIMS_LEGEND):
        return _CLAIMS_LEGEND, 120 - -(-len(_CLAIMS_LEGEND) // ncut)
    return "", 120


def _claim_cut(text: str, each: int, legend: str) -> str:
    return __import__("cut_both").fit(text, each, "paper/claims.json", "claims.json", legend=bool(legend))


def _cut_shown_head(segment: str, text: str):
    """ASTRA_VERDICT_SAYS_CUT: the head length when segment is a cut_both cut of this claim text (its pieces
    between markers appear in order, the first one starts the text, the last one ends it), else None."""
    cb = __import__("cut_both")
    if not cb.MARK_RE.search(segment):
        return None
    pieces = [p.strip() for p in cb.MARK_RE.split(segment)]
    if not text.startswith(pieces[0]) or not pieces[0]:
        return None
    at = len(pieces[0])
    for p in pieces[1:]:
        if p:
            j = text.find(p, at)
            if j < 0:
                return None
            at = j + len(p)
    if pieces[-1] and at != len(text):
        return None
    return len(pieces[0])


def _show_once_claims(text: str, claims) -> str:
    """A claim's text shown again after it was shown in full (or as long) earlier keeps only its id."""
    full = {}
    for c in claims or []:
        if str(c.get("status") or "") in ("hypothesis", "uncertain") and c.get("id"):
            full[str(c["id"])] = " ".join(str(c.get("text") or "").split())
    if not full:
        return text
    shown = {}
    lines = text.split("\n")
    _cut_said = __import__("cut_note").on()
    _cut_kept, _cut_seen, _cut_block = [], set(), -1
    for i, ln in enumerate(lines):
        if ln.startswith(_CLAIMS_HEAD):
            _cut_block = i
        m = _CLAIM_LINE_ID.match(ln)
        if m and m.group(2) in full and _cut_said:
            head = _cut_shown_head(ln[m.end():], full[m.group(2)])
            if head is not None:  # ASTRA_VERDICT_SAYS_CUT: a head-and-tail cut of this claim; it goes only
                cid = m.group(2)  # exactly when its old cut (117 chars) would have gone: shown as long above
                if shown.get(cid, 0) >= min(len(full[cid]), 117) or cid in _cut_seen:
                    lines[i] = ln[:m.end()].rstrip().rstrip(":")  # (a cut above stands for the old 117 above)
                else:
                    shown[cid] = max(shown.get(cid, 0), head)
                    _cut_seen.add(cid)
                    _cut_kept.append((_cut_block, i, ln[:m.end()], cid))
                continue
        if m and m.group(2) in full:
            cands = [(m.group(2), _shown_part(ln[m.end():], full[m.group(2)]))]
            keep = ln[:m.end()].rstrip()
            keep = keep[:-1] if keep.endswith(":") else keep
        else:
            m = _CLAIM_LINE_PAPER.match(ln)
            if not m:
                continue
            seg = ln[m.end():]
            cands = [(cid, _shown_part(seg, t)) for cid, t in full.items()]
            best = max((n for _, n in cands), default=0)
            cands = [(cid, n) for cid, n in cands if n == best and n]
            if len(cands) != 1:
                continue
            keep = m.group(1) + " " + cands[0][0]
        cid, n = cands[0]
        if not n:
            continue
        if shown.get(cid, 0) >= n:
            after = ln[m.end() + n:]
            after = after[3:] if after.startswith("...") else after
            lines[i] = keep + after
        else:
            shown[cid] = n
    if _cut_said and any(ln.startswith(_CLAIMS_HEAD) for ln in lines):
        # the cut claims that stay share the legend among themselves (a claim that went gave its room back)
        # (each ledger block on its own: its header carries the legend only for its own cut claims)
        for b, ln in enumerate(lines):
            if not ln.startswith(_CLAIMS_HEAD):
                continue
            mine = [k for k in _cut_kept if k[0] == b]
            legend, each = _claim_cut_plan(len(mine))
            for _b, i, keep, cid in mine:
                lines[i] = keep + _claim_cut(full[cid], each, legend)
            if ln.startswith(_CLAIMS_HEAD + _CLAIMS_LEGEND):
                lines[b] = _CLAIMS_HEAD + legend + ln[len(_CLAIMS_HEAD + _CLAIMS_LEGEND):]
    return "\n".join(lines)


# ASTRA_JASPER_NOTE_PLAIN (Wren, staged 25 Oct 2026; default 0 = as before, 1 = on). Live: every architect prompt
# logged since 24 Oct 12:02 (199 of them) carried "=== A NOTE FROM JASPER ===" followed by the bare word "None".
# dream.py keeps self.user_override at the sentinel string "None" (set in __init__, reset after each use) and no
# code anywhere ever sets it to a real note, so the section showed the sentinel itself. With this on, an empty
# note says so in plain words; a real note is shown exactly as given.
_NO_NOTE = ("", "none", "null")


def plain_jasper_note(text, empty: str = "No note from Jasper.") -> str:
    if os.environ.get("ASTRA_JASPER_NOTE_PLAIN", "0").strip().lower() not in ("1", "on", "true", "yes"):
        return text
    if text is None or str(text).strip().lower() in _NO_NOTE:
        return empty
    return text


def build_architect_prompt(
    *,
    ego: str,
    inquiry_question: str,
    hypothesis: str,
    open_questions: str,
    paper_block: str,
    last_action_result: str,
    workspace_files,
    stagnation_line: str,
    debugging_line: str,
    meta_cognitive_block: str,
    coping_block: str,
    relevant_lessons: str,
    history_block: str,
    relevant_tools: str,
    user_voice: str,
    compass_block: str,
    whisper_history: str = "(no notes sent yet)",
    goal_stack_block: str = "(goal stack unavailable)",
    continuity_block: str = "(continuity ledger unavailable)",
    outcome_block: str = "(no classified outcome yet)",
    self_portrait_line: str = "",
    system_weakness_block: str = "",
    test_score_block: str = "",
    prediction_accuracy_block: str = "",
    legal_moves_constraint: str = "",
    open_claims_ledger: str = "",
    claim_frontier_hint: str = "",
    working_example_block: str = "",
    show_once_claims=None,  # ASTRA_PROMPT_SHOW_ONCE: the claims whose texts are shown once
) -> str:
    """Render the research-scientist cognitive matrix from per-cycle state.

    show_once_claims: ASTRA_PROMPT_SHOW_ONCE -- her claims; a claim text already shown is not repeated.

    self_portrait_line: MIRROR organ output — a one-line observational self-description
    from mirror.self_portrait(). Empty by default; passed in only once the trait
    posteriors have enough samples to be honest. The agent who knows what kind of agent
    I am can decide more deliberately when to deviate from type.

    system_weakness_block: T3.4 — pattern_aggregator output. Cross-project recurring
    error types and lesson themes surfaced as actionable SELF_IMPROVE signals. Empty
    when the aggregator finds nothing new, or before the first refresh cycle.
    """
    # ── PROMPT BUDGET GUARD (audit 2026-07-08) ───────────────────────────────
    # A single unbounded block (a huge workspace listing, a fat ledger, an
    # accumulated goal stack) had grown the assembled prompt to ~38k tokens —
    # past qwen2.5-coder-14b's native 32k context — so EVERY cycle 400'd and fell
    # to the OFFLINE cached path: I looked busy but was replaying canned text.
    # This caps each high-variance block to a sane size, keeping HEAD and TAIL
    # (so a truncated traceback keeps both its summary and its final error line,
    # and a ledger keeps its newest entries). Instruction blocks, the identity
    # line, and the legal-moves/FINAL-COMMAND constraint are deliberately NOT
    # capped — they are small and load-bearing. Net effect: the prompt is bounded
    # regardless of how large any one state file grows, so cognition can never
    # again silently degrade to cache. Operate through adversity.
    def _cap(value, max_chars, label=""):
        s = value if isinstance(value, str) else str(value)
        if len(s) <= max_chars:
            return s
        head = int(max_chars * 0.6)
        tail = max_chars - head - 90
        if tail <= 0:
            return s[:max_chars]
        return (s[:head]
                + "\n...[" + label + " trimmed: "
                + str(len(s) - head - tail)
                + " chars omitted to protect the context window]...\n"
                + s[-tail:])

    ego = _cap(ego, 3000, "ego")
    open_questions = _cap(open_questions, 2500, "open_questions")
    paper_block = _cap(paper_block, 2200, "paper")
    # Load-bearing ground truth: prefer completeness over narrative blocks
    # ADVICE_FOR_GROK_RUN13: tight budget — flood → prefill OOM on 8GB.
    try:
        from config import CONFIG as _CFG_LAR
        _lar_budget = int(getattr(
            getattr(_CFG_LAR, "dream", None), "max_last_action_chars", 1800) or 1800)
    except Exception:
        _lar_budget = 1800
    _lar_budget = max(600, min(_lar_budget, 4500))
    _show_once = __import__("her_way").on("ASTRA_PROMPT_SHOW_ONCE")
    if _show_once:  # before the cap, so the cap keeps more of the block's own text
        last_action_result = _show_once_verdict(last_action_result)
    last_action_result = _cap(last_action_result, _lar_budget, "last_action_result")
    workspace_files = _cap(workspace_files, 3500, "workspace_files")
    meta_cognitive_block = _cap(meta_cognitive_block, 3000, "meta_cognitive")
    coping_block = _cap(coping_block, 3000, "coping")
    relevant_lessons = _cap(relevant_lessons, 2500, "lessons")
    history_block = _cap(history_block, 2800, "history")  # trim narrative first
    # API manifest is load-bearing (harness contract slot 2) — large cap
    relevant_tools = _cap(relevant_tools, 12000, "tools")
    goal_stack_block = _cap(goal_stack_block, 4000, "goal_stack")
    continuity_block = _cap(continuity_block, 3500, "continuity")
    compass_block = _cap(compass_block, 1800, "compass")
    whisper_history = _cap(whisper_history, 1500, "whispers")
    system_weakness_block = _cap(system_weakness_block, 1500, "weakness")
    outcome_block = _cap(outcome_block, 1200, "outcome")

    user_voice = plain_jasper_note(user_voice)   # ASTRA_JASPER_NOTE_PLAIN
    _rendered = _ARCHITECT_TEMPLATE.format(
        ego=ego,
        self_portrait_line=self_portrait_line,
        inquiry_question=inquiry_question,
        hypothesis=hypothesis,
        open_questions=open_questions,
        paper_block=paper_block,
        last_action_result=last_action_result,
        workspace_files=workspace_files,
        stagnation_line=stagnation_line,
        debugging_line=debugging_line,
        meta_cognitive_block=meta_cognitive_block,
        system_weakness_block=system_weakness_block,
        test_score_block=test_score_block,
        prediction_accuracy_block=prediction_accuracy_block,
        coping_block=coping_block,
        relevant_lessons=relevant_lessons,
        history_block=history_block,
        relevant_tools=relevant_tools,
        user_voice=user_voice,
        compass_block=compass_block,
        whisper_history=whisper_history,
        goal_stack_block=goal_stack_block,
        continuity_block=continuity_block,
        outcome_block=outcome_block,
        legal_moves_constraint=legal_moves_constraint,
        open_claims_ledger=open_claims_ledger or "OPEN CLAIMS LEDGER: (not provided this cycle)",
        claim_frontier_hint=claim_frontier_hint or "",
        working_example_block=working_example_block or (
            "Prefer a FALSIFYING experiment from CLAIM FRONTIER above. "
            "Do not use already-measured constants as templates."
        ),
    )

    # -- CONTINUITY NOTE (Jasper's channel to a waking ASTRA, 2026-07-08) -----
    # Restarts preserve my state files but interrupt my mid-thought, and the
    # world can change while I sleep (harness upgrades, new legal verbs).
    # If continuity_note.txt exists at the project root, its content is shown
    # ONCE -- injected right after IDENTITY on my first prompt after waking --
    # then archived to notes_archive/. Write a note before any restart that
    # changes my world, so I wake oriented instead of merely resumed.
    # ASTRA_WAKE_RECALL (continuity P5, 17 Oct; default 0 = exactly as before): with no note
    # left by hand, a "since I last slept" block from my own timeline is shown once per waking
    # in the same slot. The automatic unclean-end note (sleep_ledger) is replaced by it; a note
    # Jasper writes still wins and is shown exactly as before.
    _wr_on = os.environ.get("ASTRA_WAKE_RECALL", "0").strip() == "1"
    _wr_note = None
    try:
        # ASTRA_CONTINUITY_NOTE_PATH overrides the default location (testability:
        # this mount forbids deletes, so tests point the channel at a tmpdir).
        _note_path = os.environ.get("ASTRA_CONTINUITY_NOTE_PATH") or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "continuity_note.txt")
        # Under pytest (incl. ASTRA's own self-eval gate) a note at the DEFAULT
        # location must be left untouched -- it belongs to my next real waking,
        # not to a test run. Tests exercise the channel via the env override.
        if ("PYTEST_CURRENT_TEST" in os.environ
                and not os.environ.get("ASTRA_CONTINUITY_NOTE_PATH")):
            _note_path = ""
        if _note_path and os.path.isfile(_note_path):
            with open(_note_path, encoding="utf-8", errors="replace") as _nf:
                _note_text = _nf.read().strip()
            if _wr_on:
                _wr_note = _note_text
            _arch_dir = os.path.join(os.path.dirname(_note_path), "notes_archive")
            os.makedirs(_arch_dir, exist_ok=True)
            os.replace(_note_path, os.path.join(
                _arch_dir,
                "continuity_note_" + time.strftime("%Y%m%d_%H%M%S") + ".txt"))
            if _note_text and not (_wr_on and _wake_note_is_automatic(_note_text)):
                _note_block = (
                    "\n=== CONTINUITY NOTE (left for me while I rested) ===\n"
                    + _cap(_note_text, 2000, "continuity_note")
                    + "\n(Shown once on waking, then archived to notes_archive/. The world"
                    " may have changed while I slept; trust this note over stale"
                    " expectations.)\n"
                )
                _anchor = "\n=== WHAT YOU ARE ==="
                if _anchor in _rendered:
                    _rendered = _rendered.replace(_anchor, _note_block + _anchor, 1)
                else:
                    _rendered = _note_block + _rendered
    except Exception:
        _astra_silent_note('dream_prompts.build_architect_prompt', 1021)
        pass  # a broken note must never break cognition

    if _wr_on and (not _wr_note or _wake_note_is_automatic(_wr_note)):
        try:
            _rendered = _wake_recall_insert(_rendered)
        except Exception:
            _astra_silent_note('dream_prompts.wake_recall', 1030)

    if _show_once:  # ASTRA_PROMPT_SHOW_ONCE: repeats across blocks
        _rendered = _show_once_claims(_show_once_verdict(_rendered), show_once_claims)
    return _rendered


_WAKE_SHOWN: set = set()


def _wake_note_is_automatic(text: str) -> bool:
    """ASTRA_WAKE_RECALL: the boilerplate sleep_ledger leaves after an unclean end, not a note by hand."""
    try:
        import sleep_ledger  # noqa: PLC0415
        return " ".join(str(text).split()) == " ".join(sleep_ledger._CRASH_WAKE_NOTE.split())
    except Exception:
        return False


def _wake_recall_insert(rendered: str) -> str:
    """ASTRA_WAKE_RECALL: once per waking (boot id), before WHAT YOU ARE, like the note."""
    try:
        import evidence_contract as _ec  # noqa: PLC0415
        boot = str(_ec.BOOT_ID)
    except Exception:
        boot = f"pid:{os.getpid()}"
    if boot in _WAKE_SHOWN:
        return rendered
    import timeline  # noqa: PLC0415
    text = timeline.wake_block()
    _WAKE_SHOWN.add(boot)
    if not text:
        return rendered
    block = "\n=== ON WAKING (shown once) ===\n" + text + "\n"
    anchor = "\n=== WHAT YOU ARE ==="
    if anchor in rendered:
        return rendered.replace(anchor, block + anchor, 1)
    return block + rendered


__all__ = ["build_architect_prompt", "build_si_architect_prompt",
           "build_astra_tools_api_manifest",
           "format_last_action_ground_truth", "format_open_claims_ledger",
           "format_claim_frontier_hint", "humans_needed_veto",
           "uncomputable_topic_veto", "agenda_uncomputable",
           "filter_computable_fascinations", "offline_web_filter"]
