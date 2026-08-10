"""
honesty.py — detect experiments that simulate their own assumption instead of testing it.

The 2026-06-10 run's deepest disease: every "experiment" hard-coded the
hypothesized relationship as the data GENERATOR, then "confirmed" it —

    S = A * np.exp(-((N - B)**2) / (2 * C**2)) + D     # the parabola is built in
    ... plt.plot(N, S) ... "RECORD: C2 | simulation confirms a peak ..."

That is a demonstration of an assumption, not a test of a prediction. Claim C2
reached confidence 0.65 on such evidence. v4 policy (Jasper's choice): let the
script RUN, but tag the resulting evidence kind='demonstration' with ~0 weight,
and TEACH the model why, so the distinction can be learned rather than walled.

Three failure modes are detected:

  CIRCULAR  — closed-form expression of swept parameter (the hypothesized law
               is typed in as the data generator). Original detector.

  TRIVIAL   — script runs but produces no measurable output: no assignments,
               no numeric computation, no file writes. Just imports and print
               statements. Live 2026-06-16: exp_triple_intersection_scan.py was
               `import numpy as np; print("Initiating triple-constraint scan...")`
               — it "succeeded" and fed a full HYPOTHESIZE/VERIFY chain.

  HARDCODED — primary data is a small literal list typed into the script rather
               than measured or loaded. e.g. [0, 1, 2, 3, 4] as the dataset.

Detection has a strong bias against false positives: a script that loads data,
calls a library algorithm on real inputs, or compares two independently-computed
quantities is NOT flagged.
"""
from __future__ import annotations

import ast
import textwrap
from dataclasses import dataclass, field
from typing import List

# Calls that bring external information into the script: files, network, data
# loaders, dataset fetchers. Presence of ANY of these → not circular.
_EXTERNAL_CALL_NAMES = {
    "open", "loadtxt", "genfromtxt", "load", "read_csv", "read_json",
    "read_table", "urlopen", "get", "fetch_openml", "load_iris", "load_digits",
    "listdir", "walk", "glob", "input",
}

# Stochastic sources: randomness means the outcome is not a pure echo of the
# formula's shape choice — and agent-based / Monte-Carlo runs are legitimate
# even when the dynamics are hand-written.
_RANDOM_ATTR_HINTS = {"random", "rand", "randn", "randint", "choice", "shuffle",
                      "normal", "uniform", "poisson", "binomial"}

# Library algorithms whose OUTPUT is not hand-specified even on synthetic input
# (an optimizer, a solver, a clustering, a persistence computation can genuinely
# surprise). Attribute-name hints, lowercase.
_ALGORITHM_ATTR_HINTS = {
    "polyfit", "curve_fit", "minimize", "solve", "solve_ivp", "odeint", "eig",
    "eigvals", "svd", "fft", "ripser", "kmeans", "fit", "predict", "pagerank",
    "shortest_path", "connected_components", "erdos_renyi_graph", "barabasi_albert_graph",
}

# File-writing calls that indicate real output is being produced.
_FILE_WRITE_HINTS = {
    "savefig", "savetxt", "to_csv", "to_json", "to_excel", "dump", "write",
}

# Pure linear-algebra operations whose results on random-only data are
# mathematically determined (random matrix theory), NOT domain discoveries.
_PURE_LINEAR_ALGEBRA = frozenset({
    "svd", "eig", "eigvals", "det", "matrix_rank", "cond", "lu", "qr", "cholesky",
})

# Builtins / formatting calls that carry no domain-information weight.
# A script whose ONLY calls are from this set (plus arithmetic) is pure
# constant arithmetic — a calculator, not an experiment.
_TRIVIAL_CALL_NAMES = frozenset({
    "print", "format", "str", "float", "int", "len", "abs", "round",
    "type", "isinstance", "range", "enumerate", "zip", "sum", "max", "min",
    "sorted", "list", "dict", "set", "tuple",
})

@dataclass
class Assessment:
    circular: bool
    trivial: bool = False
    reasons: List[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        """True when any honesty issue was detected (circular OR trivial)."""
        return self.circular or self.trivial

    def teaching_note(self, name: str = "") -> str:
        what = f"'{name}'" if name else "this experiment"
        if self.trivial:
            return (
                f"[HONESTY NOTE] {what} ran but produced no measurable output "
                f"(no numeric computation, no data saved, no file written). "
                f"A script that only imports libraries and prints a status message "
                f"cannot serve as evidence for any claim — there is nothing to measure. "
                f"To produce real evidence, compute something: run an algorithm on data, "
                f"measure a quantity across conditions, save results to a file."
            )
        return (
            f"[HONESTY NOTE] {what} ran, but it SIMULATES ITS OWN ASSUMPTION: "
            + "; ".join(self.reasons)
            + ". Its output can only ever show the shape you typed into it, so it was "
              "recorded as a DEMONSTRATION (near-zero evidential weight), not an "
              "experiment. To produce real experimental evidence, measure something "
              "the code does not assume: load external data, run a stochastic or "
              "agent-based process and measure an emergent statistic, or compute the "
              "quantity two independent ways and compare."
        )


def _call_names(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                yield f.id.lower()
            elif isinstance(f, ast.Attribute):
                yield f.attr.lower()


def _structural_random(tree: ast.AST) -> bool:
    """True when some random call is a genuine DATA SOURCE. Live 2026-06-11
    14:51-20:08 (the noise loophole): every flagged-worthy simulation that run
    dressed a hand-shaped curve with `+ np.random.normal(...)` or
    `* np.random.uniform(...)`, and the blanket randomness exoneration let
    fabricated numbers (lambda_opt=2.01, tau=0.637) into the paper as
    experiment-weight evidence. A random call that lives inside an additive or
    multiplicative expression is cosmetic noise over a predetermined shape; a
    standalone random array (Monte Carlo input) is real stochasticity."""
    found = False

    def visit(node: ast.AST, in_noise_binop: bool) -> None:
        nonlocal found
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Add, ast.Sub, ast.Mult)):
            in_noise_binop = True
        if isinstance(node, ast.Call):
            f = node.func
            name = (f.attr if isinstance(f, ast.Attribute)
                    else f.id if isinstance(f, ast.Name) else "").lower()
            if name in _RANDOM_ATTR_HINTS and not in_noise_binop:
                found = True
        for child in ast.iter_child_nodes(node):
            visit(child, in_noise_binop)

    visit(tree, False)
    return found


def _is_trivial(tree: ast.AST) -> bool:
    """True when the script produces no measurable output: no variable
    assignments that compute values, no file writes. A script that only
    imports libraries and prints status messages is not an experiment.

    Live 2026-06-16: exp_triple_intersection_scan.py was
    `import numpy as np; print("Initiating triple-constraint scan...")` —
    zero assignments, no computation, yet it "succeeded" and fed a
    HYPOTHESIZE/VERIFY chain as if it had produced data."""
    # Any assignment means something was computed.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            return False
    # No assignments at all — just imports and calls (print, etc.)
    return True


def _has_hardcoded_data(tree: ast.AST) -> bool:
    """True when the script's primary data source is a small literal list of
    numbers typed directly into the code rather than measured or loaded.
    e.g. 'Entropy': [5, 8, 9, 7, 3] — five hand-picked numbers are not data."""
    for node in ast.walk(tree):
        if isinstance(node, ast.List):
            elts = node.elts
            # Small list (≤15 items) of all numeric constants = hardcoded data
            if 3 <= len(elts) <= 15 and all(
                isinstance(e, ast.Constant) and isinstance(e.value, (int, float))
                for e in elts
            ):
                return True
    return False



def _is_pure_constant_arithmetic(tree: ast.AST, calls: set) -> bool:
    """True when the script computes arithmetic on literal constants only —
    no data source, no library, no randomness.

    e.g.  baseline_U = 0.75; optimized_U = 0.52; cei = 1 - opt/base

    The result is fully predetermined by the numbers typed in. A script like
    this cannot serve as experimental evidence because running it a thousand
    times will always produce the same number.

    Live 2026-06-27: exp_calculate_cei.py did exactly this — it "computed" a
    Constraint Efficacy Index from hand-picked baseline and optimized values,
    then tried to RECORD that number as evidence for C28."""
    has_assigns = any(
        isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))
        for n in ast.walk(tree)
    )
    if not has_assigns:
        return False  # trivial check covers the no-assignment case
    # Any call beyond trivial builtins signals real computation
    return not (calls - _TRIVIAL_CALL_NAMES)


def assess_experiment_code(code: str) -> Assessment:
    """Static assessment. Returns Assessment(flagged=False) for anything that
    parses badly (syntax guards own that) or shows external input, real
    randomness, or genuine algorithmic computation."""
    # Live 2026-06-10 22:21 bug: the body after "EXPERIMENT: name | import..."
    # carries a leading space, ast.parse raised IndentationError, and the
    # blatantly circular exp_simple_entropy_scan sailed through unassessed.
    # Normalize before giving up.
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        try:
            tree = ast.parse(textwrap.dedent(str(code)).strip())
        except (SyntaxError, ValueError):
            return Assessment(False, False, ["unparseable - syntax guards own this case"])

    calls = set(_call_names(tree))

    # --- Trivial check first: no assignments at all ---
    if _is_trivial(tree):
        return Assessment(circular=False, trivial=True)

    # --- External data always makes the experiment genuine ---
    if calls & _EXTERNAL_CALL_NAMES:
        return Assessment(False)

    # --- Pure constant arithmetic: calculator masquerading as an experiment ---
    # e.g. baseline=0.75; optimized=0.52; cei=1-opt/base  (no data, no library)
    if _is_pure_constant_arithmetic(tree, calls):
        return Assessment(
            circular=True, trivial=False,
            reasons=[
                "it reads no external data and uses no library or algorithm calls",
                "all computations are pure arithmetic on literal constants typed "
                "into the script — the result is predetermined by those constants "
                "and will always be identical no matter how many times it is run",
            ],
        )

    # --- Stochasticity analysis ---
    is_random = bool(calls & _RANDOM_ATTR_HINTS) and _structural_random(tree)
    if is_random:
        # Random data fed into a REAL algorithm (optimizer, solver, graph algo,
        # ML model) → the algorithm can produce non-trivial, non-deterministic
        # output → genuine Monte-Carlo / agent-based experiment.
        real_alg = calls & (_ALGORITHM_ATTR_HINTS - _PURE_LINEAR_ALGEBRA)
        if real_alg:
            return Assessment(False)
        # Random data → pure linear-algebra decomposition (SVD, eig, det…).
        # Results follow random matrix theory (Marchenko-Pastur etc.) and say
        # nothing domain-specific. Live 2026-06-27: exp_sheaf_obstruction_simulation
        # generated np.random.randn "embeddings" then computed SVD/det — the numbers
        # are RMT constants, not sheaf-theoretic evidence.
        la_calls = calls & _PURE_LINEAR_ALGEBRA
        if la_calls:
            return Assessment(
                circular=True, trivial=False,
                reasons=[
                    "the input data is purely random (np.random) with no real "
                    "domain content — it is not drawn from model embeddings, "
                    "text corpora, or any measured phenomenon",
                    f"the computation applied ({', '.join(sorted(la_calls))}) "
                    "is a linear-algebra decomposition whose statistical properties "
                    "on random Gaussian matrices are determined by random matrix "
                    "theory, not by any real-world structure — the numbers produced "
                    "carry zero domain-specific information",
                ],
            )
        # Structural random with no algorithm at all → genuine stochasticity
        # (e.g. Monte Carlo integration, coin-flip simulation)
        return Assessment(False)

    # --- Non-random algorithm on non-external data ---
    # The algorithm itself is real even if the inputs may be synthetic.
    if calls & _ALGORITHM_ATTR_HINTS:
        return Assessment(False)

    if calls & _FILE_WRITE_HINTS:
        # Writing to disk is real work but does not clear the circular flag alone.
        pass  # fall through to shape-check

    # --- Hardcoded small list data ---
    if _has_hardcoded_data(tree) and not (calls & _EXTERNAL_CALL_NAMES):
        return Assessment(
            circular=True, trivial=False,
            reasons=[
                "it reads no external data",
                "the primary dataset is a small literal list of numbers typed "
                "directly into the script (not measured or loaded from anywhere)",
            ],
        )

    # --- Closed-form sweep: the original circular detector ---
    has_sweep = bool(calls & {"linspace", "arange", "meshgrid", "range"})
    shaping = calls & {"exp", "sin", "cos", "tanh", "log", "sqrt"}
    has_power = any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow)
                    for n in ast.walk(tree))
    if has_sweep and (shaping or has_power):
        noise_note = ("its only randomness is noise added on top of that "
                      "closed-form curve (cosmetic, not a data source)"
                      if calls & _RANDOM_ATTR_HINTS else
                      "it reads no external data and uses no randomness or "
                      "library algorithm")
        reasons = [
            noise_note,
            "the measured quantity is generated by a closed-form expression of the "
            "swept parameter (the hypothesized law is typed in as the generator)",
        ]
        return Assessment(True, False, reasons)
    return Assessment(False)
